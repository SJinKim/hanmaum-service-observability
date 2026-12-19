"""Pause only five migrated Azure rules after successful local delivery tests."""

import base64
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path


from urllib.request import HTTPRedirectHandler, Request, build_opener


def require(condition, message="Operator precondition failed"):
    if not condition:
        raise RuntimeError(message)


MOVED = {
    "azure-prod-disk-warning",
    "azure-prod-disk-critical",
    "azure-prod-memory-high",
    "azure-prod-backup-failed",
    "azure-prod-backup-overdue",
}
STATE = Path("/var/lib/hanmaum-observability/azure-local-alert-cutover")
SOURCE = Path(
    "/opt/hanmaum-service-observability/grafana/provisioning/alerting/azure-prod-alerts.yml"
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class CutoverError(RuntimeError):
    """Fixed operator-facing messages without request or response data."""


def publish(path, data):
    """Expose only complete files and never clobber a competing publication."""
    with tempfile.NamedTemporaryFile(dir=STATE) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, path)


def prepare_rollback(payload):
    """Run before the operator deploys the reviewed candidate."""
    original = SOURCE.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    if digest != payload["rollback_sha256"]:
        raise CutoverError("Rollback source drift; no snapshot taken")
    backup = STATE / (digest + ".before.yml")
    if backup.exists():
        if backup.read_bytes() != original:
            raise CutoverError("Rollback snapshot corrupted")
        return
    publish(backup, original)


def cutover(payload):
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    receipt = STATE / "receipt.json"
    receipt.unlink(missing_ok=True)
    action = payload.get("action", "activate")
    if action == "prepare":
        return prepare_rollback(payload)
    require(action in {"activate", "restore"})
    if action == "activate":
        require(
            payload["email_test_success"] is True
            and payload["discord_test_success"] is True
        )
    digest = payload["rollback_sha256"]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise CutoverError("Invalid rollback digest; no reload")
    backup = (STATE / (digest + ".before.yml")).read_bytes()
    if hashlib.sha256(backup).hexdigest() != digest:
        raise CutoverError("Invalid rollback snapshot; no reload")
    # Only the operator deploys versioned sources, including on rollback.
    expected = backup if action == "restore" else payload["candidate"].encode()
    if SOURCE.read_bytes() != expected:
        raise CutoverError("Deploy matching reviewed rule file first; no reload")
    grafana = json.loads(
        subprocess.check_output(["docker", "inspect", "hanmaum-grafana"])
    )[0]
    env = dict(v.split("=", 1) for v in grafana["Config"]["Env"] if "=" in v)
    ip = next(iter(grafana["NetworkSettings"]["Networks"].values()))["IPAddress"]
    headers = {
        "Host": env["GF_SERVER_DOMAIN"],
        "Authorization": "Basic "
        + base64.b64encode(
            (
                env["GF_SECURITY_ADMIN_USER"] + ":" + env["GF_SECURITY_ADMIN_PASSWORD"]
            ).encode()
        ).decode(),
        "Content-Type": "application/json",
    }

    def api(path, method="GET"):
        with build_opener(NoRedirect()).open(
            Request(
                "http://" + ip + ":3000" + path,
                headers=headers,
                method=method,
                data=b"{}" if method == "POST" else None,
            ),
            timeout=30,
        ) as r:
            raw = r.read()
            return json.loads(raw) if raw else None

    before = {r["uid"]: r for r in api("/api/v1/provisioning/alert-rules")}
    require(MOVED <= set(before))
    if SOURCE.read_bytes() != expected:
        raise CutoverError("Rule file changed during preflight; no reload")
    try:
        api("/api/admin/provisioning/alerting/reload", "POST")
        after = {r["uid"]: r for r in api("/api/v1/provisioning/alert-rules")}
        require(set(before) == set(after))
        for uid, rule in after.items():
            if uid in MOVED:
                require(rule["isPaused"] is (action == "activate"))
            else:
                for field in [
                    "data",
                    "for",
                    "labels",
                    "annotations",
                    "condition",
                    "isPaused",
                    "keep_firing_for",
                ]:
                    require(
                        rule.get(field) == before[uid].get(field),
                        "Unrelated rule changed: " + uid,
                    )
        external = [
            r
            for uid, r in after.items()
            if uid.startswith("azure-prod-") and not r["isPaused"]
        ]
        require(len(external) == (6 if action == "activate" else 11))
    except Exception:
        raise CutoverError(
            "Reload attempted, status unverified; check active rules and use verified rollback"
        ) from None
    if action == "restore":
        print("Previous external rules reloaded and verified")
        return
    result = {
        "migrated_external_rules_paused": 5,
        "external_azure_safety_rules_active": 6,
        "other_rules_preserved": len(after) - 11,
        "container_restarts": 0,
    }
    publish(receipt, json.dumps(result, indent=2).encode())
    print(json.dumps(result))


if __name__ == "__main__":
    import sys

    try:
        cutover(json.load(sys.stdin))
    except CutoverError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit(
            "Preflight failed before reload or receipt unavailable; verify status"
        ) from None
