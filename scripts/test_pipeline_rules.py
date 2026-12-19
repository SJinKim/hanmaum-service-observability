"""Evaluate provisioned query/threshold pairs with a synthetic one-minute scrape."""

import json
import subprocess
import tempfile
from pathlib import Path


def validate(rules):
    tests = []
    alerts = []
    prefix = "hanmaum_prod_log_shipping_"
    for rule in rules:
        if rule["labels"]["service"] != "dn-backend":
            continue
        uid = rule["uid"]
        query, condition = (row["model"] for row in rule["data"])
        if uid.endswith(("failed", "stale")) and rule["noDataState"] != "Alerting":
            raise ValueError("Missing telemetry must alert")
        expression = condition["expression"].replace("$A", "(" + query["expr"] + ")")
        alerts.append(
            dict(
                alert=uid,
                expr=expression,
                **{"for": rule["for"], "keep_firing_for": rule["keep_firing_for"]},
            )
        )
        if rule["annotations"]["__dashboardUid__"] != "azure-prod-backend-errors":
            raise ValueError("Missing error dashboard annotation")
    if len(alerts) != 5:
        raise ValueError("Expected five diagnosis rules")

    def case(name, values, start, end, aggregate=False, expect_fire=True):
        series = [
            dict(series=metric + '{job="azure-prod"}', values=samples)
            for metric, samples in values.items()
        ]
        checks = []
        for minute, firing in [(0, False), (start, expect_fire), (end, False)]:
            expected = (
                [{"exp_labels": {} if aggregate else {"job": "azure-prod"}}]
                if firing
                else []
            )
            checks.append(
                dict(
                    eval_time=f"{minute}m",
                    alertname="azure-prod-" + name,
                    exp_alerts=expected,
                )
            )
        tests.append(dict(interval="1m", input_series=series, alert_rule_test=checks))

    for counter in ("dropped_total", "truncated_total", "gap_total"):
        case("error-shipping-loss", {prefix + counter: "0 1+0x20"}, 1, 14, True)
    for name, counter in [
        ("http-5xx-burst", "http_5xx_total"),
        ("backend-error-burst", "unattributed_errors_total"),
    ]:
        metric = "hanmaum_prod_backend_" + counter
        case(name, {metric: "0 5+0x20"}, 2, 10)
        for pattern in ("0 4+0x20", "12 0+0x20"):
            case(name, {metric: pattern}, 2, 10, expect_fire=False)
    baseline = {
        prefix + key: "0+0x20"
        for key in (
            "format_error",
            "queue_depth",
            "dropped_total",
            "truncated_total",
            "gap_total",
            "state_error",
        )
    }
    for name in ("http_5xx_total", "unattributed_errors_total"):
        baseline["hanmaum_prod_backend_" + name] = "0+0x20"
    baseline.update(
        {"up": "1+0x20", prefix + "enabled": "1+0x20", prefix + "success": "1+0x20"}
    )
    for key, pattern in [
        ("success", "1 0+0x3 1+0x15"),
        ("format_error", "0 1+0x3 0+0x15"),
        ("state_error", "0 1+0x3 0+0x15"),
    ]:
        case("error-shipping-failed", {**baseline, prefix + key: pattern}, 3, 10)
    case(
        "error-shipping-stale",
        {
            prefix + "enabled": "1+0x20",
            prefix + "last_success_timestamp_seconds": "0+0x9 600+60x10",
        },
        8,
        14,
    )

    run_promtool(alerts, tests)


def run_promtool(alerts, tests):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        path.chmod(0o755)
        for file, body in [
            (
                "rules.yml",
                dict(groups=[dict(name="pipeline", interval="1m", rules=alerts)]),
            ),
            (
                "test.yml",
                dict(rule_files=["rules.yml"], evaluation_interval="1m", tests=tests),
            ),
        ]:
            (path / file).write_text(json.dumps(body))
            (path / file).chmod(0o644)
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "-v",
                tmp + ":/checks:ro",
                "-w",
                "/checks",
                "--entrypoint",
                "/bin/promtool",
                "prom/prometheus:v3.13.1",
                "test",
                "rules",
                "test.yml",
            ],
            check=True,
        )
