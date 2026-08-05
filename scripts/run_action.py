#!/usr/bin/env python3
"""Run the LeanCert verifier while preserving its report and exit contract."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

REPORT_SCHEMA = "leancert-verification-report/1"
ACTION_ERROR_SCHEMA = "leancert-action-error/1"
VALID_EXIT_CODES = frozenset(range(5))


class ActionInputError(ValueError):
    """An action input is invalid."""


@dataclass(frozen=True)
class ActionConfig:
    workspace: Path
    proof_directory: str
    require_trust: str
    timeout: float
    fail_fast: bool
    environment_availability: str
    environment_libraries: str
    report_path: Path
    report_output: str

    @classmethod
    def from_environment(cls, env: Mapping[str, str]) -> "ActionConfig":
        workspace = Path(env.get("GITHUB_WORKSPACE", os.getcwd())).resolve()
        proof_directory = env.get("LEANCERT_PROOF_DIRECTORY", "exported_proofs").strip()
        if not proof_directory:
            raise ActionInputError("proof-directory must not be empty")

        require_trust = env.get("LEANCERT_REQUIRE_TRUST", "kernel").strip()
        if require_trust != "kernel":
            raise ActionInputError("require-trust must be 'kernel'")

        timeout_text = env.get("LEANCERT_TIMEOUT", "900").strip()
        try:
            timeout = float(timeout_text)
        except ValueError as exc:
            raise ActionInputError("timeout must be a positive finite number") from exc
        if not math.isfinite(timeout) or timeout <= 0:
            raise ActionInputError("timeout must be a positive finite number")

        fail_fast_text = env.get("LEANCERT_FAIL_FAST", "false").strip().lower()
        if fail_fast_text not in {"true", "false"}:
            raise ActionInputError("fail-fast must be 'true' or 'false'")

        environment_availability = env.get("LEAN_RUNTIME_AVAILABILITY", "auto").strip()
        if environment_availability not in {"auto", "required", "local"}:
            raise ActionInputError(
                "environment-availability must be 'auto', 'required', or 'local'"
            )
        environment_libraries = env.get("LEAN_RUNTIME_LIBRARIES", "").strip()
        if environment_availability == "required" and not environment_libraries:
            raise ActionInputError(
                "environment-libraries must not be empty when availability is required"
            )

        report_output = env.get(
            "LEANCERT_REPORT_PATH", ".leancert/verification-report.json"
        ).strip()
        if not report_output:
            raise ActionInputError("report-path must not be empty")
        relative_report = Path(report_output)
        if relative_report.is_absolute():
            raise ActionInputError("report-path must be relative to GITHUB_WORKSPACE")
        report_path = (workspace / relative_report).resolve()
        if not report_path.is_relative_to(workspace) or report_path == workspace:
            raise ActionInputError("report-path must stay inside GITHUB_WORKSPACE")

        return cls(
            workspace=workspace,
            proof_directory=proof_directory,
            require_trust=require_trust,
            timeout=timeout,
            fail_fast=fail_fast_text == "true",
            environment_availability=environment_availability,
            environment_libraries=environment_libraries,
            report_path=report_path,
            report_output=report_output,
        )


def _command(config: ActionConfig) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "leancert.cli",
        "verify",
        "--require-trust",
        config.require_trust,
        "--timeout",
        format(config.timeout, "g"),
        "--format",
        "json",
    ]
    if config.fail_fast:
        command.append("--fail-fast")
    command.extend(["--", config.proof_directory])
    return command


def _validate_report(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("schema_version") != REPORT_SCHEMA:
        raise ValueError(f"expected {REPORT_SCHEMA}")
    for field in ("verified_count", "artifact_count", "exit_code"):
        if type(value.get(field)) is not int:
            raise ValueError(f"report field {field!r} must be an integer")
    if type(value.get("verified")) is not bool:
        raise ValueError("report field 'verified' must be a boolean")
    if not isinstance(value.get("artifacts"), list):
        raise ValueError("report field 'artifacts' must be a list")
    if value["artifact_count"] != len(value["artifacts"]):
        raise ValueError("artifact_count does not match artifacts")
    if value["exit_code"] not in VALID_EXIT_CODES:
        raise ValueError("report exit_code is outside the stable 0-4 range")
    return value


def _diagnostic(
    message: str, *, exit_code: int = 3, stdout: str = "", stderr: str = ""
) -> dict[str, Any]:
    return {
        "schema_version": ACTION_ERROR_SCHEMA,
        "verified": False,
        "verified_count": 0,
        "artifact_count": 0,
        "exit_code": exit_code,
        "message": message,
        "stdout": stdout[-16_384:],
        "stderr": stderr[-16_384:],
    }


def _write_report(path: Path, report: Mapping[str, Any]) -> None:
    if path.is_symlink():
        raise ActionInputError("report-path must not be a symbolic link")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(f"{path}.tmp")
    temporary.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_key_values(path_text: str | None, values: Mapping[str, object]) -> None:
    if not path_text:
        return
    with Path(path_text).open("a", encoding="utf-8", newline="\n") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")


def _markdown(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _append_summary(path_text: str | None, report: Mapping[str, Any]) -> None:
    if not path_text:
        return
    verified = bool(report.get("verified"))
    icon = "✅" if verified else "❌"
    lines = [
        "## LeanCert verification",
        "",
        f"{icon} **{report.get('verified_count', 0)}/{report.get('artifact_count', 0)}** "
        "exported claims independently kernel-checked.",
        "",
        f"Stable exit code: `{report.get('exit_code', 3)}`",
    ]
    artifacts = report.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        lines.extend(["", "| Artifact | Status | Trust |", "| --- | --- | --- |"])
        for artifact in artifacts[:50]:
            if not isinstance(artifact, dict):
                continue
            lines.append(
                f"| {_markdown(artifact.get('path', ''))} | "
                f"{_markdown(artifact.get('status', ''))} | "
                f"{_markdown(artifact.get('trust_class') or '')} |"
            )
        if len(artifacts) > 50:
            lines.extend(["", f"_Showing 50 of {len(artifacts)} artifacts._"])
    elif report.get("message"):
        lines.extend(["", _markdown(report["message"])])
    with Path(path_text).open("a", encoding="utf-8", newline="\n") as summary:
        summary.write("\n".join(lines) + "\n")


def _publish_metadata(env: Mapping[str, str], report: Mapping[str, Any], path: str) -> None:
    _append_key_values(
        env.get("GITHUB_OUTPUT"),
        {
            "verified": str(bool(report.get("verified"))).lower(),
            "verified-count": report.get("verified_count", 0),
            "artifact-count": report.get("artifact_count", 0),
            "exit-code": report.get("exit_code", 3),
            "report-path": path,
        },
    )
    _append_summary(env.get("GITHUB_STEP_SUMMARY"), report)


def run(env: Mapping[str, str] | None = None) -> int:
    environment = os.environ if env is None else env
    try:
        config = ActionConfig.from_environment(environment)
    except ActionInputError as exc:
        report_output = ".leancert/verification-report.json"
        fallback = (
            Path(environment.get("GITHUB_WORKSPACE", os.getcwd()))
            / ".leancert"
            / "verification-report.json"
        )
        report = _diagnostic(str(exc), exit_code=2)
        _write_report(fallback, report)
        _publish_metadata(environment, report, report_output)
        print(f"leancert-action: {exc}", file=sys.stderr)
        return 2

    try:
        completed = subprocess.run(
            _command(config),
            cwd=config.workspace,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        report = _diagnostic(f"could not start LeanCert verifier: {exc}")
        _write_report(config.report_path, report)
        _publish_metadata(environment, report, config.report_output)
        print(report["message"], file=sys.stderr)
        return 3

    if completed.stderr:
        print(completed.stderr, file=sys.stderr, end="")
    try:
        report = _validate_report(json.loads(completed.stdout))
    except (json.JSONDecodeError, ValueError) as exc:
        report = _diagnostic(
            f"LeanCert verifier returned an invalid JSON report: {exc}",
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        exit_code = 3
    else:
        exit_code = int(report["exit_code"])
        if completed.returncode != exit_code:
            report = _diagnostic(
                "LeanCert process exit code did not match its JSON report",
                stdout=completed.stdout,
                stderr=completed.stderr,
            )
            exit_code = 3

    _write_report(config.report_path, report)
    _publish_metadata(environment, report, config.report_output)
    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    if argv:
        print("leancert-action: this runner does not accept positional arguments", file=sys.stderr)
        return 2
    return run()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
