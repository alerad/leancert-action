from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).parents[1] / "scripts" / "run_action.py"
SPEC = importlib.util.spec_from_file_location("run_action", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
run_action = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = run_action
SPEC.loader.exec_module(run_action)


def _report(*, verified: bool = True, exit_code: int = 0) -> dict[str, object]:
    artifacts = (
        [
            {
                "path": "exports/example",
                "status": "verified" if verified else "verification_failed",
                "trust_class": "kernel",
            }
        ]
        if verified or exit_code == 1
        else []
    )
    return {
        "schema_version": "leancert-verification-report/1",
        "required_trust": "kernel",
        "verified": verified,
        "verified_count": 1 if verified else 0,
        "artifact_count": len(artifacts),
        "elapsed_seconds": 0.25,
        "exit_code": exit_code,
        "artifacts": artifacts,
    }


class RunActionTests(unittest.TestCase):
    def _environment(self, root: Path) -> dict[str, str]:
        return {
            "GITHUB_WORKSPACE": str(root),
            "GITHUB_OUTPUT": str(root / "output.txt"),
            "GITHUB_STEP_SUMMARY": str(root / "summary.md"),
            "LEANCERT_PROOF_DIRECTORY": "exports",
            "LEANCERT_REQUIRE_TRUST": "kernel",
            "LEANCERT_TIMEOUT": "45",
            "LEANCERT_FAIL_FAST": "true",
            "LEANCERT_REPORT_PATH": ".leancert/report.json",
        }

    def test_success_writes_report_outputs_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            completed = subprocess.CompletedProcess(
                args=[], returncode=0, stdout=json.dumps(_report()), stderr=""
            )
            with patch.object(run_action.subprocess, "run", return_value=completed) as runner:
                self.assertEqual(run_action.run(env), 0)

            command = runner.call_args.args[0]
            self.assertIn("--fail-fast", command)
            self.assertEqual(command[-2:], ["--", "exports"])
            self.assertEqual(runner.call_args.kwargs["cwd"], root.resolve())
            saved = json.loads((root / ".leancert/report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], "leancert-verification-report/1")
            outputs = (root / "output.txt").read_text(encoding="utf-8")
            self.assertIn("verified=true\n", outputs)
            self.assertIn("verified-count=1\n", outputs)
            self.assertIn("exit-code=0\n", outputs)
            summary = (root / "summary.md").read_text(encoding="utf-8")
            self.assertIn("1/1", summary)
            self.assertIn("exports/example", summary)

    def test_verification_failure_preserves_exit_code_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            report = _report(verified=False, exit_code=1)
            completed = subprocess.CompletedProcess(
                args=[], returncode=1, stdout=json.dumps(report), stderr="Lean rejected theorem\n"
            )
            with patch.object(run_action.subprocess, "run", return_value=completed):
                self.assertEqual(run_action.run(env), 1)
            saved = json.loads((root / ".leancert/report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["exit_code"], 1)
            self.assertEqual(saved["artifacts"][0]["status"], "verification_failed")

    def test_malformed_verifier_output_becomes_infrastructure_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            completed = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="not-json", stderr="broken"
            )
            with patch.object(run_action.subprocess, "run", return_value=completed):
                self.assertEqual(run_action.run(env), 3)
            saved = json.loads((root / ".leancert/report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], "leancert-action-error/1")
            self.assertEqual(saved["exit_code"], 3)

    def test_report_and_process_exit_codes_must_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            completed = subprocess.CompletedProcess(
                args=[], returncode=1, stdout=json.dumps(_report()), stderr=""
            )
            with patch.object(run_action.subprocess, "run", return_value=completed):
                self.assertEqual(run_action.run(env), 3)

    def test_rejects_path_escape_before_running_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            env["LEANCERT_REPORT_PATH"] = "../outside.json"
            with patch.object(run_action.subprocess, "run") as runner:
                self.assertEqual(run_action.run(env), 2)
                runner.assert_not_called()
            report_path = root / ".leancert/verification-report.json"
            self.assertTrue(report_path.is_file())
            saved = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["exit_code"], 2)
            outputs = (root / "output.txt").read_text(encoding="utf-8")
            self.assertIn("report-path=.leancert/verification-report.json", outputs)

    def test_rejects_non_finite_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            env["LEANCERT_TIMEOUT"] = "nan"
            with patch.object(run_action.subprocess, "run") as runner:
                self.assertEqual(run_action.run(env), 2)
                runner.assert_not_called()

    def test_rejects_unknown_environment_availability(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            env["LEAN_RUNTIME_AVAILABILITY"] = "sometimes"
            with patch.object(run_action.subprocess, "run") as runner:
                self.assertEqual(run_action.run(env), 2)
                runner.assert_not_called()

    def test_required_environment_needs_a_library(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = self._environment(root)
            env["LEAN_RUNTIME_AVAILABILITY"] = "required"
            env["LEAN_RUNTIME_LIBRARIES"] = ""
            with patch.object(run_action.subprocess, "run") as runner:
                self.assertEqual(run_action.run(env), 2)
                runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
