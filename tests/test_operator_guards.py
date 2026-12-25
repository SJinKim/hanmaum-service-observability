import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import operator_guard


def helper(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OperatorGuards(unittest.TestCase):
    def test_preconditions_do_not_depend_on_python_assert(self):
        for name in [
            "activate-azure-grafana-alerts",
            "complete-azure-alert-cutover",
            "deploy-azure-alerting",
            "deploy-azure-grafana",
        ]:
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                helper(name).require(False)

    def test_cutover_requires_both_successful_receipts_before_reload(self):
        module = helper("complete-azure-alert-cutover")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(module, "STATE", Path(tmp)),
            patch.object(os, "umask"),
            patch.object(module.subprocess, "check_output") as docker,
        ):
            with self.assertRaises(RuntimeError):
                module.cutover(
                    {"email_test_success": True, "discord_test_success": False}
                )
            docker.assert_not_called()

    def test_reader_rejects_missing_directory_symlink_and_public_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "loki-datasource.json"
            with self.assertRaises(FileNotFoundError):
                operator_guard.check_reader(directory)
            path.mkdir()
            with self.assertRaises(RuntimeError):
                operator_guard.check_reader(directory)
            path.rmdir()
            path.symlink_to(__file__)
            with self.assertRaises(RuntimeError):
                operator_guard.check_reader(directory)
            path.unlink()
            path.write_text("{}")
            path.chmod(0o644)
            with self.assertRaises(RuntimeError):
                operator_guard.check_reader(directory)

    def test_activation_stops_before_any_change_without_the_db_reader_file(self):
        import hashlib

        module = helper("activate-azure-grafana-alerts")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compose = root / "azure/compose.yml"
            compose.parent.mkdir()
            compose.write_text("live")
            digest = hashlib.sha256(b"live").hexdigest()
            with (
                patch.object(module, "ROOT", root),
                patch.object(module, "PRIVATE", root),
                patch.object(module, "STATE", root / "state"),
                patch.object(module, "Path", return_value=compose),
                patch.object(module, "check_reader"),
                patch.object(module, "transport_key") as key,
                patch.object(module, "command") as command,
                patch.object(os, "umask"),
                self.assertRaisesRegex(FileNotFoundError, "db-reader"),
            ):
                module.activate(
                    dict(compose_before_sha256=digest, collector_before_sha256=digest)
                )
            key.assert_not_called()
            command.assert_not_called()
            self.assertEqual("live", compose.read_text())

    def test_transport_key_consumed_even_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "test.key"
            key.write_text("fixture")
            key.chmod(0o600)
            info = list(key.lstat())
            info[4] = 0
            with (
                patch.object(Path, "lstat", return_value=os.stat_result(info)),
                self.assertRaises(ValueError),
            ):
                with operator_guard.transport_key(key):
                    raise ValueError("invalid ciphertext")
            self.assertFalse(key.exists())

    def test_cutover_never_reloads_after_source_or_snapshot_drift(self):
        import hashlib

        module = helper("complete-azure-alert-cutover")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(module, "STATE", Path(tmp)),
            patch.object(module, "SOURCE", Path(tmp) / "source.yml"),
            patch.object(os, "umask"),
            patch.object(module.subprocess, "check_output") as docker,
        ):
            digest = hashlib.sha256(b"original").hexdigest()
            params = dict(
                rollback_sha256=digest,
                candidate="reviewed",
                email_test_success=True,
                discord_test_success=True,
            )
            module.SOURCE.write_bytes(b"original")
            module.cutover(dict(params, action="prepare"))
            backup = Path(tmp) / (digest + ".before.yml")
            self.assertEqual(backup.read_bytes(), b"original")
            with self.assertRaisesRegex(module.CutoverError, "no reload"):
                module.cutover(params)
            module.SOURCE.write_text("reviewed")
            with self.assertRaisesRegex(module.CutoverError, "no reload"):
                module.cutover(dict(params, action="restore"))
            backup.write_bytes(b"corrupt")
            with self.assertRaisesRegex(module.CutoverError, "no reload"):
                module.cutover(params)
            docker.assert_not_called()

    def test_protected_file_modes_and_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            file = directory / "loki-datasource.json"
            file.write_text("fixture")
            for uid, mode in [(472, 0o644), (0, 0o400), (472, 0o400)]:
                file.chmod(mode)
                info = list(file.lstat())
                info[4] = uid
                with patch.object(Path, "lstat", return_value=os.stat_result(info)):
                    if uid == 472 and mode == 0o400:
                        operator_guard.check_reader(directory)
                    else:
                        with self.assertRaises(RuntimeError):
                            operator_guard.check_reader(directory)
                    with self.assertRaises(RuntimeError):
                        if uid != 0:
                            with operator_guard.transport_key(file):
                                self.fail("wrong key owner")
                        else:
                            info[0] |= 0o044
                            with patch.object(
                                Path, "lstat", return_value=os.stat_result(info)
                            ):
                                with operator_guard.transport_key(file):
                                    self.fail("public key file")

    def test_prepare_activate_and_restore_preserve_other_rules(self):
        import hashlib
        import json
        from unittest.mock import MagicMock

        module = helper("complete-azure-alert-cutover")
        digest = hashlib.sha256(b"active").hexdigest()
        params = dict(
            rollback_sha256=digest,
            candidate="paused",
            email_test_success=True,
            discord_test_success=True,
        )
        inspect = json.dumps(
            [
                dict(
                    Config=dict(
                        Env=[
                            "GF_SERVER_DOMAIN=test",
                            "GF_SECURITY_ADMIN_USER=test",
                            "GF_SECURITY_ADMIN_PASSWORD=fixture",
                        ]
                    ),
                    NetworkSettings=dict(
                        Networks=dict(local=dict(IPAddress="127.0.0.1"))
                    ),
                )
            ]
        )

        def rules(paused, count=6, foreign=False):
            return json.dumps(
                [dict(uid=uid, isPaused=paused) for uid in module.MOVED]
                + [
                    dict(uid=f"azure-prod-extra-{i}", isPaused=False)
                    for i in range(count)
                ]
                + [dict(uid="unrelated", isPaused=foreign)]
            ).encode()

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(module, "STATE", Path(tmp)),
            patch.object(module, "SOURCE", Path(tmp) / "source.yml"),
            patch.object(os, "umask"),
            patch.object(module.subprocess, "check_output", return_value=inspect),
            patch.object(module, "build_opener") as opener,
        ):
            response = MagicMock()
            opener.return_value.open.return_value.__enter__.return_value = response
            module.SOURCE.write_bytes(b"active")
            module.cutover(dict(params, action="prepare"))
            receipt = Path(tmp) / "receipt.json"
            backup = Path(tmp) / (digest + ".before.yml")
            for scenario, attempt in [
                ("ok", [rules(False), b"", rules(True)]),
                ("reload failed", [rules(False), OSError("test")]),
                ("foreign change", [rules(False), b"", rules(True, foreign=True)]),
                ("unexpected count", [rules(False, 3), b"", rules(True, 3)]),
            ]:
                with self.subTest(scenario=scenario):
                    module.SOURCE.write_text("paused")
                    receipt.write_text("stale")
                    response.read.side_effect = attempt
                    if scenario == "ok":
                        module.cutover(params)
                        self.assertEqual(
                            6,
                            json.loads(receipt.read_text())[
                                "external_azure_safety_rules_active"
                            ],
                        )
                    else:
                        with self.assertRaisesRegex(
                            module.CutoverError, "status unverified"
                        ):
                            module.cutover(params)
                        self.assertFalse(receipt.exists())
                    module.SOURCE.write_bytes(backup.read_bytes())
                    response.read.side_effect = [rules(True), b"", rules(False)]
                    module.cutover(dict(params, action="restore"))
                    self.assertFalse(receipt.exists())
            for result in (
                [rules(True, 3), b"", rules(False, 3)],
                [rules(True), b"", rules(False, foreign=True)],
                [rules(True), OSError("test")],
            ):
                receipt.write_text("stale")
                response.read.side_effect = result
                with self.assertRaisesRegex(module.CutoverError, "status unverified"):
                    module.cutover(dict(params, action="restore"))
                self.assertFalse(receipt.exists())
                response.read.side_effect = [rules(True), b"", rules(False)]
                module.cutover(dict(params, action="restore"))
                self.assertFalse(receipt.exists())
