"""Unit tests for the `archguard` command-line interface."""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from archguard import core
from archguard.cli import EXIT_ERROR, EXIT_OK, EXIT_VIOLATIONS, main

SRC_DIR = Path(__file__).resolve().parents[2] / "src"

ARCHITECTURE = """@startuml
package "UI" {
  class View
}
package "Service" {
  class Service
}
package "Data" {
  class Repository
}
View --> Service
Service --> Repository
@enduml
"""

COMPLIANT_CODE = """
class Repository:
    def find_all(self):
        pass

class Service:
    def __init__(self, repo: Repository):
        self.repo = repo

    def get(self):
        return self.repo.find_all()

class View:
    def __init__(self, service: Service):
        self.service = service

    def render(self):
        return self.service.get()
"""

VIOLATING_CODE = """
class Repository:
    def find_all(self):
        pass

class View:
    def __init__(self, repo: Repository):
        self.repo = repo

    def render(self):
        return self.repo.find_all()
"""


@pytest.fixture
def arch_file(tmp_path):
    path = tmp_path / "arch.puml"
    path.write_text(ARCHITECTURE)
    return str(path)


def _code_file(tmp_path, source):
    path = tmp_path / "code.py"
    path.write_text(source)
    return str(path)


class TestAnalyzeCommand:
    def test_compliant_code_exits_zero(self, tmp_path, arch_file):
        output = tmp_path / "violations.json"

        code = main([
            "analyze", "--architecture", arch_file,
            "--code", _code_file(tmp_path, COMPLIANT_CODE),
            "--output", str(output),
        ])

        assert code == EXIT_OK
        assert json.loads(output.read_text())["total_violations"] == 0

    def test_violations_exit_one(self, tmp_path, arch_file):
        output = tmp_path / "violations.json"

        code = main([
            "analyze", "--architecture", arch_file,
            "--code", _code_file(tmp_path, VIOLATING_CODE),
            "--output", str(output),
        ])

        assert code == EXIT_VIOLATIONS
        assert json.loads(output.read_text())["total_violations"] > 0

    def test_missing_architecture_file_exits_two(self, tmp_path, capsys):
        code = main([
            "analyze", "--architecture", str(tmp_path / "missing.puml"),
            "--code", _code_file(tmp_path, COMPLIANT_CODE),
            "--output", str(tmp_path / "out.json"),
        ])

        assert code == EXIT_ERROR
        assert "archguard: error:" in capsys.readouterr().err

    def test_missing_code_path_exits_two(self, tmp_path, arch_file, capsys):
        code = main([
            "analyze", "--architecture", arch_file,
            "--code", str(tmp_path / "does_not_exist"),
            "--output", str(tmp_path / "out.json"),
        ])

        assert code == EXIT_ERROR
        assert "archguard: error:" in capsys.readouterr().err

    def test_unparseable_code_exits_two(self, tmp_path, arch_file):
        code = main([
            "analyze", "--architecture", arch_file,
            "--code", _code_file(tmp_path, "class Broken(\n"),
            "--output", str(tmp_path / "out.json"),
        ])

        assert code == EXIT_ERROR

    def test_explain_without_api_key_still_reports_violations(
        self, tmp_path, arch_file, monkeypatch, capsys
    ):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)

        code = main([
            "analyze", "--architecture", arch_file,
            "--code", _code_file(tmp_path, VIOLATING_CODE),
            "--output", str(tmp_path / "out.json"),
            "--explain",
        ])

        assert code == EXIT_VIOLATIONS
        assert "Explanations were requested but unavailable" in capsys.readouterr().out


class TestExportArchitectureCommand:
    def test_writes_architecture_json(self, tmp_path, arch_file):
        output = tmp_path / "architecture.json"

        code = main(["export-architecture", "--architecture", arch_file, "--output", str(output)])

        assert code == EXIT_OK
        data = json.loads(output.read_text())
        assert "View" in data["classes"]

    def test_missing_architecture_file_exits_two(self, tmp_path):
        code = main([
            "export-architecture",
            "--architecture", str(tmp_path / "missing.puml"),
            "--output", str(tmp_path / "architecture.json"),
        ])

        assert code == EXIT_ERROR


class TestArgumentParsing:
    def test_missing_subcommand_is_a_usage_error(self):
        with pytest.raises(SystemExit) as exc:
            main([])
        assert exc.value.code == EXIT_ERROR

    def test_missing_required_flag_is_a_usage_error(self):
        with pytest.raises(SystemExit) as exc:
            main(["analyze", "--code", "src/"])
        assert exc.value.code == EXIT_ERROR

    @pytest.mark.parametrize("position", ["before", "after"])
    def test_verbose_accepted_before_or_after_subcommand(self, tmp_path, arch_file, position):
        args = [
            "analyze", "--architecture", arch_file,
            "--code", _code_file(tmp_path, COMPLIANT_CODE),
            "--output", str(tmp_path / "out.json"),
        ]
        args = ["-v", *args] if position == "before" else [*args, "-v"]

        with patch("archguard.cli.set_log_level") as set_level:
            code = main(args)

        assert code == EXIT_OK
        set_level.assert_called_once_with(logging.INFO)

    @pytest.mark.parametrize(
        "flags, expected_level",
        [([], logging.WARNING), (["-v"], logging.INFO), (["-vv"], logging.DEBUG)],
    )
    def test_verbosity_maps_to_log_level(self, tmp_path, arch_file, flags, expected_level):
        """Quiet by default (warnings/errors only), -v progress, -vv debug."""
        with patch("archguard.cli.set_log_level") as set_level:
            main([
                *flags,
                "analyze", "--architecture", arch_file,
                "--code", _code_file(tmp_path, COMPLIANT_CODE),
                "--output", str(tmp_path / "out.json"),
            ])

        set_level.assert_called_once_with(expected_level)


class TestOutputStreams:
    """Results go to stdout, logs to stderr. Run in a real subprocess so the
    actual stream wiring is tested, not pytest's capture of it."""

    def _run(self, tmp_path, arch_file, *extra):
        env = {**os.environ, "PYTHONPATH": str(SRC_DIR)}
        return subprocess.run(
            [
                sys.executable, "-m", "archguard", *extra,
                "analyze", "--architecture", arch_file,
                "--code", _code_file(tmp_path, COMPLIANT_CODE),
                "--output", str(tmp_path / "out.json"),
            ],
            capture_output=True, text=True, env=env,
        )

    def test_default_run_prints_results_without_log_noise(self, tmp_path, arch_file):
        result = self._run(tmp_path, arch_file)

        assert result.returncode == EXIT_OK
        assert "Analysis complete. 0 violations found." in result.stdout
        assert " - INFO - " not in result.stdout
        assert " - INFO - " not in result.stderr  # quiet by default

    def test_verbose_logs_go_to_stderr_not_stdout(self, tmp_path, arch_file):
        result = self._run(tmp_path, arch_file, "-v")

        assert "INFO" in result.stderr
        assert "INFO" not in result.stdout
        assert "Analysis complete." in result.stdout


class TestLegacyCoreEntryPoint:
    def test_python_m_archguard_core_still_runs_analyze(self, tmp_path, arch_file):
        """Old flat-flag invocation (no subcommand) keeps working."""
        argv = [
            "archguard.core", "--architecture", arch_file,
            "--code", _code_file(tmp_path, VIOLATING_CODE),
            "--output", str(tmp_path / "out.json"),
        ]

        with patch("sys.argv", argv), pytest.raises(SystemExit) as exc:
            core.main()

        assert exc.value.code == EXIT_VIOLATIONS
