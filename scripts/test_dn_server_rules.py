"""Check the DN server alerts against synthetic scrapes of the backend."""

from test_pipeline_rules import run_promtool

UP = 'up{job="spring-services",service="dn-server",environment="production"}'
PAUSE = 'hanmaum_prod_backup_pause_pending{job="azure-prod",environment="production"}'


def requests(status):
    return (
        'http_server_requests_seconds_count{job="spring-services",service="dn-server",'
        'environment="production",status="%s"}' % status
    )


def validate_dn_server(rules):
    by_uid = {rule["uid"]: rule for rule in rules}
    alerts, tests = [], []
    for uid in ("azure-prod-dn-server-down", "azure-prod-dn-server-5xx"):
        query, condition = (row["model"] for row in by_uid[uid]["data"])
        expr = condition["expression"].replace("$A", "(" + query["expr"] + ")")
        alerts.append({"alert": uid, "expr": expr, "for": by_uid[uid]["for"]})
    if by_uid["azure-prod-dn-server-down"]["noDataState"] != "Alerting":
        raise ValueError("A missing DN server target must alert")

    def case(uid, minute, series, fires):
        labels = {"environment": "production"}
        tests.append(
            dict(
                interval="1m",
                input_series=[dict(series=k, values=v) for k, v in series.items()],
                alert_rule_test=[
                    dict(
                        eval_time=f"{minute}m",
                        alertname="azure-prod-dn-server-" + uid,
                        exp_alerts=[{"exp_labels": labels}] if fires else [],
                    )
                ],
            )
        )

    case("down", 10, {UP: "1+0x15", PAUSE: "0+0x15"}, False)
    case("down", 10, {UP: "1+0x4 0+0x10", PAUSE: "0+0x15"}, True)
    # The nightly backup stops the backend on purpose.
    case("down", 10, {UP: "1+0x4 0+0x10", PAUSE: "0+0x3 1+0x11"}, False)
    # The target vanished from the configuration, the host metrics are still there.
    case("down", 10, {PAUSE: "0+0x15"}, True)
    case("5xx", 10, {requests(200): "0+10x15", requests(500): "0+2x15"}, True)
    # Many requests, few errors: below five percent.
    case("5xx", 10, {requests(200): "0+100x15", requests(500): "0+2x15"}, False)
    # High share, but only a single error.
    case("5xx", 10, {requests(200): "0+1x15", requests(500): "0+0x8 1+0x6"}, False)
    case("5xx", 10, {requests(200): "0+10x15", requests(404): "0+50x15"}, False)
    run_promtool(alerts, tests)
