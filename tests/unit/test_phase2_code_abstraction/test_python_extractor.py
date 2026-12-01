"""Unit tests for PythonExtractor.

Tests high-level extraction interface.
"""

import pytest
import tempfile
from pathlib import Path
from unittest.mock import patch

from archguard.phase2_code_abstraction.extraction_cache import ExtractionCache
from archguard.phase2_code_abstraction.extractors.base import Extractor
from archguard.phase2_code_abstraction.extractors.python_extractor import PythonExtractor


class TestPythonExtractor:
    """Tests for PythonExtractor high-level interface."""

    def test_init(self):
        """Test PythonExtractor initialization."""
        extractor = PythonExtractor()
        assert extractor.wrapper is not None
        assert extractor.walker is not None

    def test_extract_from_string_simple(self):
        """Test extracting from simple code string."""
        code = """
class UserService:
    def get_user(self):
        pass
"""
        extractor = PythonExtractor()
        result = extractor.extract_from_string(code)

        assert "classes" in result
        assert "calls" in result
        assert "UserService" in result["classes"]

    def test_extract_from_string_with_calls(self):
        """Test extracting code with method calls."""
        code = """
class A:
    def method(self):
        pass

class B:
    def __init__(self, a):
        self.a = a

    def process(self):
        return self.a.method()
"""
        extractor = PythonExtractor()
        result = extractor.extract_from_string(code)

        assert len(result["calls"]) > 0
        # Should find call from B to A
        assert any(
            c["source_class"] == "B" and c["target_class"] == "A"
            for c in result["calls"]
        )

    def test_extract_from_file(self, tmp_path):
        """Test extracting from a file."""
        file = tmp_path / "service.py"
        code = """
class UserService:
    def get_user(self, user_id):
        pass

    def save_user(self, user_id, data):
        pass
"""
        file.write_text(code)

        extractor = PythonExtractor()
        result = extractor.extract_from_file(str(file))

        assert "UserService" in result["classes"]
        assert "get_user" in result["classes"]["UserService"]["methods"]
        assert "save_user" in result["classes"]["UserService"]["methods"]

    def test_extract_from_file_not_exists(self):
        """Test that non-existent file raises FileNotFoundError."""
        extractor = PythonExtractor()

        with pytest.raises(FileNotFoundError):
            extractor.extract_from_file("/nonexistent/file.py")

    def test_extract_from_file_syntax_error(self, tmp_path):
        """Test that syntax error in file raises SyntaxError."""
        file = tmp_path / "bad.py"
        file.write_text("class MyClass(\n")  # Incomplete

        extractor = PythonExtractor()
        with pytest.raises(SyntaxError):
            extractor.extract_from_file(str(file))

    def test_extract_from_files_multiple(self, tmp_path):
        """Test extracting from multiple files."""
        file1 = tmp_path / "file1.py"
        file1.write_text("class Service1:\n    pass")

        file2 = tmp_path / "file2.py"
        file2.write_text("class Service2:\n    pass")

        extractor = PythonExtractor()
        result = extractor.extract_from_files([str(file1), str(file2)])

        assert "Service1" in result["classes"]
        assert "Service2" in result["classes"]
        assert len(result["classes"]) == 2

    def test_extract_from_files_aggregates_calls(self, tmp_path):
        """Test that extract_from_files aggregates calls from all files."""
        file1 = tmp_path / "file1.py"
        file1.write_text("""
class A:
    def method(self):
        pass
""")

        file2 = tmp_path / "file2.py"
        file2.write_text("""
class B:
    def __init__(self, a):
        self.a = a

    def process(self):
        return self.a.method()
""")

        extractor = PythonExtractor()
        result = extractor.extract_from_files([str(file1), str(file2)])

        # Should have calls from both files
        assert len(result["calls"]) > 0

    def test_extract_inheritance_patterns(self):
        """Test extracting inheritance patterns."""
        code = """
class BaseService:
    def __init__(self, repo):
        self.repo = repo

class UserService(BaseService):
    def get_user(self, user_id):
        return self.repo.find_by_id(user_id)
"""
        extractor = PythonExtractor()
        result = extractor.extract_from_string(code)

        assert "BaseService" in result["classes"]
        assert "UserService" in result["classes"]
        assert "BaseService" in result["classes"]["UserService"]["base_classes"]

    def test_extract_composition_patterns(self):
        """Test extracting composition patterns."""
        code = """
class Repository:
    def find_by_id(self, id):
        pass

class Service:
    def __init__(self, repo):
        self.repo = repo

    def get_item(self, id):
        return self.repo.find_by_id(id)
"""
        extractor = PythonExtractor()
        result = extractor.extract_from_string(code)

        calls = result["calls"]
        # Should find call from Service to Repository
        assert any(
            c["source_class"] == "Service" and
            c["target_class"] == "Repository"
            for c in calls
        )

    def test_extract_from_empty_file(self, tmp_path):
        """Test extracting from empty Python file."""
        file = tmp_path / "empty.py"
        file.write_text("")

        extractor = PythonExtractor()
        result = extractor.extract_from_file(str(file))

        assert result["classes"] == {}
        assert result["calls"] == []

    def test_extract_with_only_functions(self):
        """Test extracting file with only functions (no classes)."""
        code = """
def function1():
    pass

def function2():
    pass
"""
        extractor = PythonExtractor()
        result = extractor.extract_from_string(code)

        # Should extract functions but no classes
        assert len(result["classes"]) == 0


class TestPythonExtractorCrossFileResolution:
    """Tests for cross-file call resolution (Batch 3)."""

    def test_resolves_via_explicit_import(self, tmp_path):
        """An explicit `from module import ClassName` should resolve at high
        confidence, even when the guessed dependency name wouldn't otherwise
        match anything within the calling file."""
        repo_file = tmp_path / "repository.py"
        repo_file.write_text("""
class Repository:
    def find(self):
        pass
""")

        service_file = tmp_path / "service.py"
        service_file.write_text("""
from repository import Repository

class Service:
    def __init__(self, repo):
        self.repo = repo

    def get(self):
        return self.repo.find()
""")

        extractor = PythonExtractor()
        extracted = extractor.extract_from_files([str(repo_file), str(service_file)])

        match = next(c for c in extracted["calls"] if c["source_class"] == "Service")
        assert match["target_class"] == "Repository"
        assert match["resolution_method"] == "cross_file_import"

    def test_resolves_via_nested_module_path(self, tmp_path):
        """Module paths should be derived relative to the common project
        root, so imports written for a real package layout still match."""
        (tmp_path / "app" / "services").mkdir(parents=True)
        (tmp_path / "app" / "controllers").mkdir(parents=True)
        (tmp_path / "app" / "__init__.py").write_text("")
        (tmp_path / "app" / "services" / "__init__.py").write_text("")
        (tmp_path / "app" / "controllers" / "__init__.py").write_text("")

        user_service = tmp_path / "app" / "services" / "user.py"
        user_service.write_text("""
class UserService:
    def get(self):
        pass
""")

        controller = tmp_path / "app" / "controllers" / "main.py"
        controller.write_text("""
from app.services.user import UserService

class Controller:
    def __init__(self, user_service):
        self.user_service = user_service

    def handle(self):
        return self.user_service.get()
""")

        extractor = PythonExtractor()
        extracted = extractor.extract_from_files([str(user_service), str(controller)])

        match = next(c for c in extracted["calls"] if c["source_class"] == "Controller")
        assert match["target_class"] == "UserService"
        assert match["resolution_method"] == "cross_file_import"

    def test_ambiguous_cross_file_name_stays_unresolved(self, tmp_path):
        """When two different files each define a class with the same name,
        an unannotated guess of that name can't safely pick one - it should
        stay unresolved rather than silently choosing whichever file happened
        to be processed first."""
        handler_a = tmp_path / "module_a.py"
        handler_a.write_text("""
class Handler:
    def run(self):
        pass
""")

        handler_b = tmp_path / "module_b.py"
        handler_b.write_text("""
class Handler:
    def run(self):
        pass
""")

        caller = tmp_path / "caller.py"
        caller.write_text("""
class Dispatcher:
    def __init__(self, handler):
        self.handler = handler

    def dispatch(self):
        return self.handler.run()
""")

        extractor = PythonExtractor()
        extracted = extractor.extract_from_files([str(handler_a), str(handler_b), str(caller)])

        match = next(c for c in extracted["calls"] if c["source_class"] == "Dispatcher")
        assert match["resolution_method"] == "unresolved"

    def test_unique_bare_name_resolves_without_import(self, tmp_path):
        """A guessed name that's unique across every extracted file is safe
        to use even with no explicit import statement written."""
        service_a = tmp_path / "service_a.py"
        service_a.write_text("""
class ServiceA:
    def operation(self):
        pass
""")

        service_b = tmp_path / "service_b.py"
        service_b.write_text("""
class ServiceB:
    def __init__(self, service_a):
        self.service_a = service_a

    def process(self):
        return self.service_a.operation()
""")

        extractor = PythonExtractor()
        extracted = extractor.extract_from_files([str(service_a), str(service_b)])

        match = next(c for c in extracted["calls"] if c["source_class"] == "ServiceB")
        assert match["target_class"] == "ServiceA"
        assert match["resolution_method"] == "cross_file_unique_name"

    def test_each_class_tagged_with_originating_file_path(self, tmp_path):
        """Multi-file extraction should preserve which file each class came
        from, not silently default to an empty file_path."""
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    pass")
        file2 = tmp_path / "b.py"
        file2.write_text("class B:\n    pass")

        extractor = PythonExtractor()
        extracted = extractor.extract_from_files([str(file1), str(file2)])

        assert extracted["classes"]["A"]["file_path"] == str(file1)
        assert extracted["classes"]["B"]["file_path"] == str(file2)


class TestPythonExtractorIsAnExtractor:
    """PythonExtractor must satisfy the Extractor interface (Batch 5)."""

    def test_python_extractor_is_an_extractor(self):
        assert isinstance(PythonExtractor(), Extractor)

    def test_extractor_cannot_be_instantiated_directly(self):
        with pytest.raises(TypeError):
            Extractor()


class TestPythonExtractorCaching:
    """Tests for optional caching in extract_from_files (Batch 5)."""

    def test_cache_is_off_by_default(self, tmp_path):
        """No cache passed in - every call re-parses, no files written."""
        cache_dir = tmp_path / "cache"
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    pass")

        extractor = PythonExtractor()
        extractor.extract_from_files([str(file1)])

        assert not cache_dir.exists()

    def test_second_call_hits_cache_instead_of_reparsing(self, tmp_path):
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    def method(self):\n        pass")
        cache = ExtractionCache(str(tmp_path / "cache"))
        extractor = PythonExtractor()

        original = PythonExtractor.extract_from_file
        call_count = {"n": 0}

        def counting_extract(self, filepath):
            call_count["n"] += 1
            return original(self, filepath)

        with patch.object(PythonExtractor, "extract_from_file", counting_extract):
            first = extractor.extract_from_files([str(file1)], cache=cache)
            assert call_count["n"] == 1

            second = extractor.extract_from_files([str(file1)], cache=cache)
            assert call_count["n"] == 1  # no new parse - served from cache

        assert first == second

    def test_changed_file_invalidates_cache_automatically(self, tmp_path):
        """Content-hash keying means no explicit invalidation is needed -
        a changed file just gets a different key and misses."""
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    pass")
        cache = ExtractionCache(str(tmp_path / "cache"))
        extractor = PythonExtractor()

        extractor.extract_from_files([str(file1)], cache=cache)

        file1.write_text("class A:\n    def new_method(self):\n        pass")
        result = extractor.extract_from_files([str(file1)], cache=cache)

        assert "new_method" in result["classes"]["A"]["methods"]


class TestPythonExtractorParallelExtraction:
    """Tests for parallel extraction of cache misses (Batch 5)."""

    def test_parallel_extraction_matches_sequential_result(self, tmp_path):
        """Correctness check: extracting the same files with the parallel
        path forced on vs. off should produce the same classes."""
        filepaths = []
        for i in range(10):  # above PARALLEL_THRESHOLD, so the parallel path engages
            f = tmp_path / f"service_{i}.py"
            f.write_text(f"class Service{i}:\n    def method(self):\n        pass\n")
            filepaths.append(str(f))

        extractor = PythonExtractor()
        parallel_result = extractor.extract_from_files(filepaths, max_workers=2)
        sequential_result = extractor.extract_from_files(filepaths, max_workers=1)

        assert set(parallel_result["classes"].keys()) == set(sequential_result["classes"].keys())
        assert len(parallel_result["classes"]) == 10

    def test_few_files_stay_sequential_by_default(self, tmp_path):
        """Below PARALLEL_THRESHOLD, extraction shouldn't spin up a process
        pool at all - just a correctness/no-crash check on the common case."""
        file1 = tmp_path / "a.py"
        file1.write_text("class A:\n    pass")

        extractor = PythonExtractor()
        result = extractor.extract_from_files([str(file1)])

        assert "A" in result["classes"]
