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
