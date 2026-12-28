"""Check actual Grafana query/condition pairs against synthetic Azure targets."""
import json
import sys

from test_pipeline_rules import run_promtool


def validate_backup(rules, local=False):
    by_uid = {rule["uid"]: rule for rule in rules}
    alerts, tests = [], []

    def case(name, minutes, samples, expected):
        uid = "azure-prod-" + name
        rule = by_uid[uid]
        if rule["isPaused"] != (not local and name in ("backup-failed", "backup-overdue")):
            raise ValueError("Unexpected alert owner: " + uid)
        if name == 'backup-failed' and rule['noDataState'] != 'Alerting':
            raise ValueError('Missing backup telemetry must alert')
        query, condition = (row["model"] for row in rule["data"])
        expr = condition["expression"].replace("$A", "(" + query["expr"] + ")")
        if not any(item["alert"] == uid for item in alerts):
            alerts.append({"alert": uid, "expr": expr, "for": rule["for"] or "0s"})
        checks = []
        for minute in sorted({max(0, minutes - 1), minutes}):
            checks.append(dict(
                eval_time=f"{minute}m", alertname=uid,
                exp_alerts=[dict(exp_labels=dict(job="azure-prod", **labels))
                            for labels in expected if minute >= minutes],
            ))
        tests.append(dict(
            interval="1m", alert_rule_test=checks,
            input_series=[dict(series=metric, values=f"{value}+0x15")
                          for metric, value in samples.items()],
        ))

    def series(metric, instance="a", container=None):
        label = f',container="{container}"' if container else ""
        return metric + '{job="azure-prod",instance="' + instance + '"' + label + '}'

    target = [dict(instance="a")]
    case("backup-failed", 0, {series("hanmaum_prod_backup_last_attempt_success"): 0}, target)
    # At t=180 the deadline is equal, first exceeded at minute 4, firing at 14.
    case("backup-overdue", 14, {series("hanmaum_prod_backup_deadline_timestamp_seconds"): 180}, target)
    if not local:
        pause = series("hanmaum_prod_backup_pause_pending")
        case("backup-pause-stuck", 10, {pause: 1}, target)
        case("backup-pause-missing", 2, {series("up"): 1}, target)
        case("backup-pause-missing", 2, {series("up"): 1, pause: 0}, [])
        case("backup-pause-missing", 2, {series("up"): 0}, [])
        down = {series("hanmaum_prod_container_up", host, service): 0
                for host, service in [("a", "dn_backend"), ("a", "keycloak"), ("a", "grafana"),
                                      ("a", "postgres"), ("b", "dn_backend")]}
        case("container-down", 2, {**down, pause: 1}, [
            dict(instance="a", container="postgres"), dict(instance="b", container="dn_backend")
        ])
        case("container-down", 2, {series("hanmaum_prod_container_up", "a", "keycloak"): 0},
             [dict(instance="a", container="keycloak")])
        case("container-down", 2, {series("hanmaum_prod_container_up", "a", "grafana"): 0},
             [dict(instance="a", container="grafana")])
    run_promtool(alerts, tests)


if __name__ == "__main__":
    validate_backup(json.load(sys.stdin))
