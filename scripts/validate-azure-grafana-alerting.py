import base64
import json
import subprocess
import time
from pathlib import Path

from render_loki_datasource import render
from test_pipeline_rules import validate
from test_backup_rules import validate_backup
from test_dn_server_rules import validate_dn_server

if not __debug__:
    raise RuntimeError("Run validation without -O")
root = Path(__file__).resolve().parents[1]
(root / "build").mkdir(exist_ok=True)
contacts = root / "build/validation-contacts.yaml"
contacts.write_text(
    json.dumps(
        {
            "apiVersion": 1,
            "contactPoints": [
                {
                    "orgId": 1,
                    "name": "Azure PROD",
                    "receivers": [
                        {
                            "uid": "azure-prod-mail",
                            "type": "email",
                            "settings": {
                                "addresses": "hanmaum.dev@gmail.com",
                                "singleEmail": True,
                            },
                        },
                        {
                            "uid": "azure-prod-discord",
                            "type": "discord",
                            "settings": {
                                "url": "https://discord.com/api/webhooks/validation/validation"
                            },
                        },
                    ],
                }
            ],
        }
    )
)
datasource = root / "build/validation-loki.yaml"
fixture = "validation-only-reader-$HOSTNAME-${HOME}-$$-" + "x" * 40
document = render(fixture)
reader = document["datasources"][0]
assert reader["url"] == "https://grafana.st.hanmaum.de/azure-prod-logs"
reader["url"] = "http://127.0.0.1:8123"
datasource.write_text(json.dumps(document))
db_reader = root / "build/validation-db-reader"
db_reader.write_text("validation-only-db-reader")
probe = None
name = None


def run(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout


try:
    name = run(
        [
            "docker",
            "create",
            "--network",
            "none",
            "--memory",
            "384m",
            "-e",
            "GF_SECURITY_ADMIN_PASSWORD=validation-only",
            "-e",
            "GF_AUTH_ANONYMOUS_ENABLED=false",
            "-v",
            str(root / "azure/grafana/provisioning") + ":/etc/grafana/provisioning:ro",
            "-v",
            str(root / "azure/grafana/dashboards") + ":/var/lib/grafana/dashboards:ro",
            "-v",
            str(contacts)
            + ":/etc/grafana/provisioning/alerting/contacts.runtime.yaml:ro",
            "-v",
            str(datasource)
            + ":/etc/grafana/provisioning/datasources/loki.runtime.yaml:ro",
            "-v",
            str(db_reader) + ":/run/secrets/db-reader:ro",
            "grafana/grafana:13.1.1",
        ]
    ).strip()
    run(["docker", "start", name])
    auth = base64.b64encode(b"admin:validation-only").decode()

    def api(path):
        return json.loads(
            run(
                [
                    "docker",
                    "exec",
                    name,
                    "wget",
                    "-qO-",
                    "--header",
                    "Authorization: Basic " + auth,
                    "http://127.0.0.1:3000" + path,
                ]
            )
        )

    for _ in range(30):
        try:
            if api("/api/health")["database"] == "ok":
                break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Isolated Grafana validation did not start")
    rules = api("/api/v1/provisioning/alert-rules")
    assert len(rules) == 12
    assert all(
        not r["isPaused"] and r["labels"]["monitoring_scope"] == "azure-prod-local"
        for r in rules
    )
    assert {r["uid"] for r in rules} == {
        "azure-prod-disk-warning",
        "azure-prod-disk-critical",
        "azure-prod-memory-high",
        "azure-prod-backup-failed",
        "azure-prod-backup-overdue",
        "azure-prod-http-5xx-burst",
        "azure-prod-backend-error-burst",
        "azure-prod-error-shipping-failed",
        "azure-prod-error-shipping-stale",
        "azure-prod-error-shipping-loss",
        "azure-prod-dn-server-down",
        "azure-prod-dn-server-5xx",
    }
    assert {
        c["type"]
        for c in api("/api/v1/provisioning/contact-points")
        if c["name"] == "Azure PROD"
    } == {"email", "discord"}
    assert api("/api/v1/provisioning/policies")["receiver"] == "Azure PROD"
    ds = api("/api/datasources/uid/loki-prod")
    assert ds["basicAuth"] and ds["basicAuthUser"] == "azure-prod-reader"
    assert ds["secureJsonFields"]["basicAuthPassword"]
    assert "validation-only-reader-" not in json.dumps(ds)
    db = api("/api/datasources/uid/dn-prod-postgres")
    assert db["user"] == "grafana_reader" and db["readOnly"]
    assert db["secureJsonFields"]["password"]
    assert "validation-only-db-reader" not in json.dumps(db)
    # Verify actual Basic auth bytes after Grafana provisioning, entirely on loopback.
    server = """
import base64, http.server, sys
expected='Basic '+base64.b64encode(('azure-prod-reader:'+sys.argv[1]).encode()).decode()
class Handler(http.server.BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200 if self.headers.get('Authorization')==expected else 403)
  self.end_headers()
  self.wfile.write(b'{"authenticated":true}')
http.server.HTTPServer(('127.0.0.1',8123), Handler).serve_forever()
"""
    probe = run(
        [
            "docker",
            "run",
            "-d",
            "--network",
            "container:" + name,
            "python:3.12-slim-bookworm",
            "python",
            "-c",
            server,
            fixture,
        ]
    ).strip()
    for _ in range(10):
        try:
            if api("/api/datasources/proxy/uid/loki-prod/loki/api/v1/labels")[
                "authenticated"
            ]:
                break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Grafana proxy failed credential round trip")
    assert (
        api("/api/dashboards/uid/azure-prod-backend-errors")["dashboard"]["uid"]
        == "azure-prod-backend-errors"
    )
    validate(rules)
    validate_backup(rules, local=True)
    validate_dn_server(rules)
    assert api("/api/dashboards/uid/dn-server-endpoints")["dashboard"]["uid"] == "dn-server-endpoints"
    print(
        "Validated 12 local Grafana rules, two contact integrations, secure reader datasource and error dashboard in isolated network."
    )
finally:
    if probe:
        subprocess.run(["docker", "rm", "-f", probe], capture_output=True)
    if name:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
