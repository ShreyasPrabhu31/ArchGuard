"""Unit tests for the ArchGuard core orchestrator."""

import json
from unittest.mock import MagicMock, patch

import pytest

from archguard.common.exceptions import ConfigurationError
from archguard.core import ArchGuard


SIMPLE_ARCHITECTURE = """@startuml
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


def _write_architecture(tmp_path):
    arch_file = tmp_path / "arch.puml"
    arch_file.write_text(SIMPLE_ARCHITECTURE)
    return str(arch_file)


class TestLoadArchitecture:
    def test_load_architecture_builds_graph(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        assert referee.architecture_graph is not None
        assert "View" in referee.architecture_graph.classes
        assert referee.architecture_graph.is_edge_allowed("View", "Service")

    def test_load_architecture_missing_file_raises(self):
        referee = ArchGuard()
        with pytest.raises(FileNotFoundError):
            referee.load_architecture("/nonexistent/arch.puml")


class TestAnalyze:
    def test_analyze_without_load_architecture_raises(self, tmp_path):
        referee = ArchGuard()
        code_file = tmp_path / "code.py"
        code_file.write_text("class View:\n    pass")

        with pytest.raises(ConfigurationError):
            referee.analyze(str(code_file))

    def test_analyze_nonexistent_code_path_raises(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        with pytest.raises(FileNotFoundError):
            referee.analyze(str(tmp_path / "does_not_exist"))

    def test_analyze_detects_layer_bypass_violation(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_file = tmp_path / "code.py"
        code_file.write_text("""
class Repository:
    def find_all(self):
        pass

class Service:
    def __init__(self, repo: Repository):
        self.repo = repo

    def get(self):
        return self.repo.find_all()

class View:
    def __init__(self, repo: Repository):
        self.repo = repo

    def render(self):
        # Violation: View skips Service and calls Repository directly
        return self.repo.find_all()
""")

        violations, explanations = referee.analyze(str(code_file))

        assert explanations is None  # explain=False by default
        assert any(
            v.source_class == "View" and v.target_class == "Repository"
            for v in violations
        )

    def test_analyze_compliant_code_has_no_violations(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_file = tmp_path / "code.py"
        code_file.write_text("""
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
""")

        violations, _ = referee.analyze(str(code_file))

        assert len(violations) == 0

    def test_analyze_directory_discovers_all_python_files(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_dir = tmp_path / "src"
        code_dir.mkdir()
        (code_dir / "a.py").write_text("class Repository:\n    def find_all(self):\n        pass")
        (code_dir / "b.py").write_text(
            "from a import Repository\n\n"
            "class Service:\n"
            "    def __init__(self, repo: Repository):\n"
            "        self.repo = repo\n"
        )

        violations, _ = referee.analyze(str(code_dir))

        assert referee.code_graph is not None
        assert "Repository" in referee.code_graph.classes
        assert "Service" in referee.code_graph.classes

    def test_analyze_empty_directory_returns_no_violations(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        violations, explanations = referee.analyze(str(empty_dir))

        assert violations == set()
        assert explanations is None

    def test_analyze_with_explain_calls_gemini(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_file = tmp_path / "code.py"
        code_file.write_text("""
class Repository:
    def find_all(self):
        pass

class View:
    def __init__(self, repo: Repository):
        self.repo = repo

    def render(self):
        return self.repo.find_all()
""")

        fake_response = MagicMock()
        fake_response.explanations = []
        fake_response.code_fixes = []

        with patch("archguard.core.GeminiClient") as MockClient:
            MockClient.return_value.explain_violations.return_value = fake_response
            violations, explanations = referee.analyze(str(code_file), explain=True)

        assert len(violations) > 0
        MockClient.return_value.explain_violations.assert_called_once()
        assert explanations is fake_response

    def test_analyze_explain_without_api_key_skips_gracefully(self, tmp_path, monkeypatch):
        """Missing/invalid credentials for the optional Phase 4 step must not
        take down an otherwise-successful Phase 1-3 analysis."""
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_file = tmp_path / "code.py"
        code_file.write_text("""
class Repository:
    def find_all(self):
        pass

class View:
    def __init__(self, repo: Repository):
        self.repo = repo

    def render(self):
        return self.repo.find_all()
""")

        violations, explanations = referee.analyze(str(code_file), explain=True, api_key=None)

        assert len(violations) > 0  # Phase 1-3 results still returned
        assert explanations is None  # Phase 4 silently skipped


class TestExportViolations:
    def test_export_violations_writes_valid_json(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        code_file = tmp_path / "code.py"
        code_file.write_text("""
class Repository:
    def find_all(self):
        pass

class View:
    def __init__(self, repo: Repository):
        self.repo = repo

    def render(self):
        return self.repo.find_all()
""")
        violations, _ = referee.analyze(str(code_file))

        output_file = tmp_path / "violations.json"
        referee.export_violations(str(output_file), violations)

        data = json.loads(output_file.read_text())
        assert data["total_violations"] == len(violations)

    def test_export_violations_empty_set(self, tmp_path):
        referee = ArchGuard()
        output_file = tmp_path / "violations.json"

        referee.export_violations(str(output_file), set())

        data = json.loads(output_file.read_text())
        assert data["total_violations"] == 0


class TestExportArchitecture:
    def test_export_architecture_without_load_raises(self, tmp_path):
        referee = ArchGuard()
        with pytest.raises(ConfigurationError):
            referee.export_architecture(str(tmp_path / "arch.json"))

    def test_export_architecture_writes_valid_json(self, tmp_path):
        referee = ArchGuard()
        referee.load_architecture(_write_architecture(tmp_path))

        output_file = tmp_path / "arch.json"
        referee.export_architecture(str(output_file))

        data = json.loads(output_file.read_text())
        assert "View" in data["classes"]
        assert any(e["source"] == "View" and e["target"] == "Service" for e in data["edges"])


class TestDiscoverPythonFiles:
    def test_single_file(self, tmp_path):
        code_file = tmp_path / "a.py"
        code_file.write_text("class A:\n    pass")

        result = ArchGuard._discover_python_files(str(code_file))

        assert result == [str(code_file)]

    def test_directory_recursive(self, tmp_path):
        (tmp_path / "sub").mkdir()
        (tmp_path / "a.py").write_text("class A:\n    pass")
        (tmp_path / "sub" / "b.py").write_text("class B:\n    pass")
        (tmp_path / "not_python.txt").write_text("ignore me")

        result = ArchGuard._discover_python_files(str(tmp_path))

        assert len(result) == 2
        assert all(p.endswith(".py") for p in result)

    def test_nonexistent_path_raises(self):
        with pytest.raises(FileNotFoundError):
            ArchGuard._discover_python_files("/nonexistent/path")
