"""Explicit operator activation; secret payload arrives only as RSA-OAEP chunks."""

import base64
import hashlib
import json
import os
import smtplib
import ssl
import subprocess
import time
from pathlib import Path


from urllib.request import HTTPRedirectHandler, Request, build_opener

from operator_guard import check_grafana_file, check_reader, transport_key

def require(condition, message="Operator precondition failed"):
    if not condition:
        raise RuntimeError(message)



ROOT = Path("/opt/hanmaum-observability-azure")
PRIVATE = Path("/etc/hanmaum-observability-azure")
STATE = Path("/var/lib/hanmaum-monitoring/grafana-prod/alerts")
LOCAL_UIDS = {
    "azure-prod-disk-warning",
    "azure-prod-disk-critical",
    "azure-prod-memory-high",
    "azure-prod-backup-failed",
    "azure-prod-backup-overdue",
}

LOCAL_UIDS.update(
    {
        "azure-prod-http-5xx-burst",
        "azure-prod-backend-error-burst",
        "azure-prod-error-shipping-failed",
        "azure-prod-error-shipping-stale",
        "azure-prod-error-shipping-loss",
    }
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def command(args, timeout=120):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError("Operator command failed")
    return r.stdout


def inspect(name):
    return json.loads(command(["docker", "inspect", name]))[0]


def activate(payload):
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    compose = ROOT / "azure/compose.yml"
    collector = Path("/opt/hanmaum-monitoring/collect_prod_metrics.py")
    for path, digest in [
        (compose, payload["compose_before_sha256"]),
        (collector, payload["collector_before_sha256"]),
    ]:
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            "Live source drift; no overwrite",
        )
    check_reader(PRIVATE)
    check_grafana_file(PRIVATE / "db-reader")
    with transport_key() as key:
        plaintext = b"".join(
            subprocess.run(
                [
                    "openssl",
                    "pkeyutl",
                    "-decrypt",
                    "-inkey",
                    key,
                    "-pkeyopt",
                    "rsa_padding_mode:oaep",
                    "-pkeyopt",
                    "rsa_oaep_md:sha256",
                ],
                input=base64.b64decode(block),
                capture_output=True,
                check=True,
            ).stdout
            for block in payload["secret_chunks"]
        )
    secret = json.loads(plaintext)
    smtp = secret["smtp"]
    contacts = secret["contacts"]
    require(
        smtp["host"] == "smtp.gmail.com"
        and smtp["port"] == 587
        and smtp["user"] == smtp["recipient"] == "hanmaum.dev@gmail.com"
    )
    require(
        {r["type"] for r in contacts["contactPoints"][0]["receivers"]}
        == {"email", "discord"}
    )
    from urllib.parse import urlparse

    for receiver in contacts["contactPoints"][0]["receivers"]:
        if receiver["type"] == "email":
            require(receiver["settings"]["addresses"] == smtp["recipient"])
        else:
            url = urlparse(receiver["settings"]["url"])
            require(
                url.scheme == "https"
                and url.hostname in {"discord.com", "discordapp.com"}
                and url.path.startswith("/api/webhooks/")
            )
    with smtplib.SMTP(smtp["host"], smtp["port"], timeout=20) as client:
        client.ehlo()
        client.starttls(context=ssl.create_default_context())
        client.ehlo()
        client.login(smtp["user"], smtp["password"])
    before = {
        v["Id"]: (v["Name"], v["State"]["StartedAt"])
        for v in json.loads(
            command(["docker", "inspect", *command(["docker", "ps", "-q"]).split()])
        )
    }
    grafana = inspect("ecosystem-grafana-prod")
    volume = next(
        v["Name"] for v in grafana["Mounts"] if v["Destination"] == "/var/lib/grafana"
    )
    (STATE / "compose.before.yml").write_bytes(compose.read_bytes())
    (STATE / "collector.before.py").write_bytes(collector.read_bytes())
    for name, value in [
        ("smtp-password", smtp["password"]),
        ("alerting-contacts.json", json.dumps(contacts)),
    ]:
        path = PRIVATE / name
        if path.exists():
            require(path.read_text() == value, "Existing monitoring credential differs")
        else:
            path.write_text(value)
        os.chown(path, 472, 0)
        path.chmod(0o400)
    for name, value in payload["files"].items():
        require(
            name == "azure/compose.yml"
            or name.startswith("azure/grafana/provisioning/alerting/")
        )
        require(".." not in Path(name).parts)
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o755)
        if path.exists() and path != compose:
            require(path.read_text() == value, "Existing provisioning differs")
        path.write_text(value)
        path.chmod(0o644)
    collector.write_text(payload["collector"])
    collector.chmod(0o644)
    command(["systemctl", "start", "hanmaum-prod-metrics.service"])
    args = ["docker", "compose", "-f", str(compose)]
    command(args + ["config", "--quiet"])
    command(args + ["up", "-d", "--no-deps", "grafana"])
    for _ in range(45):
        g = inspect("ecosystem-grafana-prod")
        if g["State"].get("Health", {}).get("Status") == "healthy":
            break
        time.sleep(2)
    else:
        raise RuntimeError("Grafana startup failed; external alerts retained")
    require(
        next(v["Name"] for v in g["Mounts"] if v["Destination"] == "/var/lib/grafana")
        == volume
    )
    for identifier, (name, started) in before.items():
        if identifier == grafana["Id"]:
            continue
        current = inspect(identifier)
        require(
            current["State"]["Running"] and current["State"]["StartedAt"] == started,
            "Unrelated container changed: " + name,
        )
    command(["systemctl", "start", "hanmaum-prod-metrics.service"])
    ip = next(iter(g["NetworkSettings"]["Networks"].values()))["IPAddress"]
    auth = base64.b64encode(
        ("admin.prod:" + (PRIVATE / "admin-password").read_text()).encode()
    ).decode()

    def api(path, method="GET", data=None):
        req = Request(
            "http://" + ip + ":3000" + path,
            headers={
                "Host": "grafana.prod.ldn-hanmaum.de",
                "Authorization": "Basic " + auth,
                "Content-Type": "application/json",
            },
            method=method,
            data=json.dumps(data).encode() if data is not None else None,
        )
        with build_opener(NoRedirect()).open(req, timeout=40) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    rules = api("/api/v1/provisioning/alert-rules")
    require(
        {r["uid"] for r in rules} == LOCAL_UIDS
        and all(not r["isPaused"] for r in rules)
    )
    require(api("/api/v1/provisioning/policies")["receiver"] == "Azure PROD")
    preferences = api("/api/org/preferences")
    preferences = {
        k: v
        for k, v in preferences.items()
        if k in ["theme", "timezone", "weekStart", "language", "homeDashboardUID"]
    }
    preferences["homeDashboardUID"] = "azure-prod-overview"
    api("/api/org/preferences", "PUT", preferences)
    path = (
        "/apis/notifications.alerting.grafana.app/v1beta1/namespaces/default/receivers"
    )
    receiver = next(r for r in api(path)["items"] if r["spec"]["title"] == "Azure PROD")
    tests = {}
    for integration in receiver["spec"]["integrations"]:
        definition = next(
            r
            for r in contacts["contactPoints"][0]["receivers"]
            if r["uid"] == integration["uid"]
        )
        integration["settings"] = definition["settings"]
        integration.pop("secureFields", None)
        body = {
            "integration": integration,
            "alert": {
                "labels": {
                    "alertname": "Azure PROD Zustellungstest – kein Ausfall",
                    "severity": "info",
                    "environment": "production",
                },
                "annotations": {
                    "summary": "Einmaliger Test der Azure-Grafana-Alarmierung. Keine Aktion am Server erforderlich."
                },
            },
        }
        result = api(path + "/" + receiver["metadata"]["name"] + "/test", "POST", body)
        tests[integration["type"]] = result.get("status") == "success"
    require(
        tests == {"email": True, "discord": True},
        "Delivery test failed; external alerts retained",
    )
    result = {
        "azure_local_rules": len(LOCAL_UIDS),
        "email_test_success": tests["email"],
        "discord_test_success": tests["discord"],
        "other_containers_preserved": len(before) - 1,
        "external_pause_pending": True,
        "grafana_volume_preserved": True,
    }
    (STATE / "receipt.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
