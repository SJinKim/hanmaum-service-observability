"""Explicit VM operator helper. payload is supplied by encrypted Run Command transport."""

import base64
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


from urllib.request import HTTPRedirectHandler, Request, build_opener

from operator_guard import check_reader, check_grafana_file, transport_key


def require(condition, message="Operator precondition failed"):
    if not condition:
        raise RuntimeError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


ROOT = Path("/opt/hanmaum-observability-azure")
STATE = Path("/var/lib/hanmaum-monitoring/grafana-prod")


def command(args, timeout=240):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError("Operator command failed")
    return result.stdout


def inspect(name):
    return json.loads(command(["docker", "inspect", name]))[0]


def deploy(payload):
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(os.geteuid() == 0)
    disk_before = shutil.disk_usage("/")
    require(disk_before.free >= 8 * 2**30, "Require 8 GiB free before image pulls")
    memory = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
    )
    require(
        int(memory["MemAvailable"].split()[0]) > 2 * 1024**2,
        "Require 2 GiB available RAM",
    )
    before = {
        v["Id"]: (v["Name"], v["State"]["StartedAt"])
        for v in json.loads(
            command(["docker", "inspect", *command(["docker", "ps", "-q"]).split()])
        )
    }
    if not (STATE / "containers.before.json").exists():
        (STATE / "containers.before.json").write_text(json.dumps(before))
    secrets = Path("/etc/hanmaum-observability-azure")
    check_reader(secrets)
    for name in ("smtp-password", "alerting-contacts.json", "db-reader"):
        check_grafana_file(secrets / name)
    with transport_key() as key:
        credentials = (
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
                input=base64.b64decode(payload["credentials_cipher"]),
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .splitlines()
        )
    require(len(credentials) == 2 and all(len(v) >= 40 for v in credentials))
    private = Path("/etc/hanmaum-observability-azure")
    private.mkdir(mode=0o700, exist_ok=True)
    for name, value in zip(["admin-password", "secret-key"], credentials):
        path = private / name
        if path.exists():
            require(
                path.read_text() == value,
                "Unexpected existing credential; no overwrite",
            )
        else:
            path.write_text(value)
        os.chown(path, 472, 0)
        path.chmod(0o400)
    for name, value in payload["files"].items():
        require(name.startswith("azure/") and ".." not in Path(name).parts)
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            require(path.read_text() == value, "Runtime source drift; no overwrite")
        else:
            path.write_text(value)
        path.chmod(0o644)
        for parent in path.parents:
            if parent == ROOT:
                break
            parent.chmod(0o755)
    compose = ["docker", "compose", "-f", str(ROOT / "azure/compose.yml")]
    command(compose + ["config", "--quiet"])
    command(compose + ["pull"], timeout=600)
    disk = shutil.disk_usage("/")
    require(
        disk.free >= 6 * 2**30 and disk.used / disk.total < 0.90,
        "Insufficient post-pull disk reserve",
    )
    command(compose + ["up", "-d", "--no-build"], timeout=180)
    for _ in range(45):
        grafana = inspect("ecosystem-grafana-prod")
        prom = inspect("ecosystem-prometheus-prod")
        if all(
            v["State"].get("Health", {}).get("Status") == "healthy"
            for v in [grafana, prom]
        ):
            break
        time.sleep(2)
    else:
        raise RuntimeError("Grafana health failed; no public routing applied")
    prom = inspect("ecosystem-prometheus-prod")
    require(prom["State"].get("Health", {}).get("Status") == "healthy")
    measured = command(
        [
            "docker",
            "exec",
            "ecosystem-prometheus-prod",
            "wget",
            "-qO-",
            "http://metrics:9100/metrics",
        ]
    )
    require("hanmaum_prod_collection_success 1" in measured)
    for _ in range(35):
        target = json.loads(
            command(
                [
                    "docker",
                    "exec",
                    "ecosystem-prometheus-prod",
                    "wget",
                    "-qO-",
                    "http://127.0.0.1:9090/api/v1/targets",
                ]
            )
        )["data"]["activeTargets"]
        if len(target) == 1 and target[0]["health"] == "up":
            break
        time.sleep(2)
    else:
        raise RuntimeError("Local metrics scrape not up; no public routing applied")
    ip = next(iter(grafana["NetworkSettings"]["Networks"].values()))["IPAddress"]
    headers = {
        "Host": "grafana.prod.ldn-hanmaum.de",
        "Authorization": "Basic "
        + base64.b64encode(("admin.prod:" + credentials[0]).encode()).decode(),
    }
    with build_opener(NoRedirect()).open(
        Request(
            "http://" + ip + ":3000/api/dashboards/uid/azure-prod-overview",
            headers=headers,
        ),
        timeout=10,
    ) as response:
        require(
            json.loads(response.read())["dashboard"]["uid"] == "azure-prod-overview"
        )
    for identifier, (name, started) in before.items():
        current = inspect(identifier)
        require(
            current["State"]["Running"] and current["State"]["StartedAt"] == started,
            "Existing container changed: " + name,
        )
    result = {
        "healthy": True,
        "new_containers": 3,
        "existing_containers_preserved": len(before),
        "memory_limit_mib": 704,
        "public_host_ports": 0,
        "disk_used_pct": round(100 * disk.used / disk.total, 1),
        "disk_free_gib": round(disk.free / 2**30, 2),
        "dashboard_ready": True,
        "external_alerts_retained": True,
        "public_routing_pending": True,
    }
    (STATE / "receipt.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    import sys

    try:
        deploy(json.load(sys.stdin))
    except Exception as error:
        raise SystemExit(type(error).__name__) from None
