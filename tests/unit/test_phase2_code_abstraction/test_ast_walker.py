"""Unit tests for ASTWalker.

Tests AST extraction of classes, methods, and calls.
"""

import pytest

from archguard.phase2_code_abstraction.tree_sitter_wrapper import TreeSitterWrapper
from archguard.phase2_code_abstraction.ast_walker import ASTWalker


class TestASTWalker:
    """Tests for ASTWalker extraction logic."""

    def test_init(self):
        """Test ASTWalker initialization."""
        walker = ASTWalker()
        assert walker.classes == {}
        assert walker.calls == []
        assert walker.current_class is None
        assert walker.current_method is None

    def test_walk_empty_code(self):
        """Test walking empty code."""
        code = ""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert result["classes"] == {}
        assert result["calls"] == []

    def test_walk_single_class(self):
        """Test walking code with single class."""
        code = "class MyClass:\n    pass"
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert "MyClass" in result["classes"]
        assert result["classes"]["MyClass"]["name"] == "MyClass"

    def test_walk_class_with_base(self):
        """Test walking class with base class."""
        code = """
class Base:
    pass

class Derived(Base):
    pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert "Derived" in result["classes"]
        assert "Base" in result["classes"]["Derived"]["base_classes"]

    def test_walk_class_with_multiple_bases(self):
        """Test class with multiple base classes."""
        code = """
class A:
    pass

class B:
    pass

class C(A, B):
    pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert len(result["classes"]["C"]["base_classes"]) == 2
        assert "A" in result["classes"]["C"]["base_classes"]
        assert "B" in result["classes"]["C"]["base_classes"]

    def test_walk_class_with_methods(self):
        """Test walking class with methods."""
        code = """
class MyClass:
    def method1(self):
        pass

    def method2(self):
        pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert "MyClass" in result["classes"]
        methods = result["classes"]["MyClass"]["methods"]
        assert "method1" in methods
        assert "method2" in methods

    def test_walk_method_calls_self(self):
        """Test walking method calls to self."""
        code = """
class MyClass:
    def __init__(self, service):
        self.service = service

    def method1(self):
        return self.service.get()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        calls = result["calls"]
        # Should find call to service.get()
        assert len(calls) > 0
        # At least one call should be from MyClass.method1
        assert any(c["source_class"] == "MyClass" for c in calls)

    def test_walk_method_calls_between_classes(self):
        """Test walking method calls between different classes."""
        code = """
class ServiceA:
    def do_work(self):
        pass

class ServiceB:
    def __init__(self, service_a):
        self.service_a = service_a

    def process(self):
        return self.service_a.do_work()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        calls = result["calls"]
        # Should find call from ServiceB.process to ServiceA.do_work
        assert len(calls) > 0
        assert any(
            c["source_class"] == "ServiceB" and
            c["target_class"] == "ServiceA"
            for c in calls
        )

    def test_walk_multiple_classes(self):
        """Test walking multiple classes."""
        code = """
class ClassA:
    pass

class ClassB:
    pass

class ClassC:
    pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        assert len(result["classes"]) == 3
        assert "ClassA" in result["classes"]
        assert "ClassB" in result["classes"]
        assert "ClassC" in result["classes"]

    def test_walk_with_line_numbers(self):
        """Test that line numbers are captured."""
        code = """
class MyClass:
    def method(self):
        pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        # Line numbers should be >= 1
        assert result["classes"]["MyClass"]["line_number"] > 0
        assert result["classes"]["MyClass"]["methods"]["method"]["line_number"] > 0

    def test_walk_chained_calls(self):
        """Test walking chained method calls."""
        code = """
class Model:
    def filter(self):
        return self

    def get(self):
        return self

class Service:
    def __init__(self, model):
        self.model = model

    def fetch(self):
        return self.model.filter().get()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        calls = result["calls"]
        # Should find calls from Service to Model
        assert any(
            c["source_class"] == "Service" and
            c["target_class"] == "Model"
            for c in calls
        )

    def test_walk_async_methods(self):
        """Test walking async method definitions."""
        code = """
class AsyncService:
    async def fetch(self):
        pass

    async def process(self):
        pass
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)

        walker = ASTWalker()
        result = walker.walk(parsed)

        methods = result["classes"]["AsyncService"]["methods"]
        assert "fetch" in methods
        assert "process" in methods


class TestASTWalkerResolutionConfidence:
    """Tests for confidence-tagged call resolution (Batch 1)."""

    def test_type_annotated_dependency_is_high_confidence(self):
        """A constructor type annotation should resolve directly, no guessing."""
        code = """
class Repository:
    def find(self):
        pass

class Service:
    def __init__(self, repo: Repository):
        self.repo = repo

    def get(self):
        return self.repo.find()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        calls = result["calls"]
        match = next(c for c in calls if c["source_class"] == "Service")
        assert match["target_class"] == "Repository"
        assert match["resolution_method"] == "type_annotated"

    def test_direct_instantiation_is_high_confidence(self):
        """self.x = SomeClass() names the real class directly, no guessing needed."""
        code = """
class CacheManager:
    def get(self, key):
        pass

class Repository:
    def __init__(self):
        self.cache = CacheManager()

    def find(self, key):
        return self.cache.get(key)
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(c for c in result["calls"] if c["source_class"] == "Repository")
        assert match["target_class"] == "CacheManager"
        assert match["resolution_method"] == "direct_instantiation"

    def test_super_call_resolves_to_sole_base_class(self):
        """super().method() should resolve when there's exactly one base class."""
        code = """
class BaseRepository:
    def __init__(self):
        pass

class UserRepository(BaseRepository):
    def __init__(self):
        super().__init__()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(
            (c for c in result["calls"] if c["source_class"] == "UserRepository"), None
        )
        assert match is not None
        assert match["target_class"] == "BaseRepository"
        assert match["resolution_method"] == "super_call"

    def test_super_call_ambiguous_with_multiple_bases_is_dropped(self):
        """With multiple inheritance, we can't guess which base super() resolves
        to at call time, so the call shouldn't be fabricated."""
        code = """
class A:
    def __init__(self):
        pass

class B:
    def __init__(self):
        pass

class C(A, B):
    def __init__(self):
        super().__init__()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        assert not any(c["source_class"] == "C" for c in result["calls"])

    def test_class_name_reference_is_upgraded_from_unresolved(self):
        """ClassName.static_method() is an unambiguous reference to a real
        class, not a guess, and should be tagged accordingly."""
        code = """
class BaseRepository:
    @staticmethod
    def validate_id(entity_id):
        pass

class Service:
    def check(self, entity_id):
        return BaseRepository.validate_id(entity_id)
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(c for c in result["calls"] if c["source_class"] == "Service")
        assert match["target_class"] == "BaseRepository"
        assert match["resolution_method"] == "class_name_reference"

    def test_ambiguous_heuristic_guess_stays_unresolved(self):
        """When an unannotated param-name guess fuzzy-matches multiple real
        classes, picking one silently would just be a coin flip - it should
        be reported unresolved instead, not guessed."""
        code = """
class UserService:
    def do(self):
        pass

class OrderService:
    def do(self):
        pass

class Controller:
    def __init__(self, service):
        self.service = service

    def handle(self):
        return self.service.do()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(c for c in result["calls"] if c["source_class"] == "Controller")
        assert match["resolution_method"] == "unresolved"

    def test_unambiguous_heuristic_guess_resolves_via_fuzzy_match(self):
        """When exactly one known class matches the guess, it's safe to use -
        this is the common `service` -> `UserService` abbreviation case."""
        code = """
class UserService:
    def do(self):
        pass

class Controller:
    def __init__(self, service):
        self.service = service

    def handle(self):
        return self.service.do()
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(c for c in result["calls"] if c["source_class"] == "Controller")
        assert match["target_class"] == "UserService"
        assert match["resolution_method"] == "fuzzy_match"

    def test_inherited_dependency_resolves_through_base_class(self):
        """A subclass without its own __init__ should still resolve attributes
        assigned by a base class's __init__."""
        code = """
class CacheManager:
    def get(self, key):
        pass

class BaseRepository:
    def __init__(self):
        self.cache = CacheManager()

class UserRepository(BaseRepository):
    def find(self, key):
        return self.cache.get(key)
"""
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        match = next(c for c in result["calls"] if c["source_class"] == "UserRepository")
        assert match["target_class"] == "CacheManager"
        assert match["resolution_method"] == "direct_instantiation"

    def test_walker_state_does_not_leak_across_separate_walk_calls(self):
        """Reusing one ASTWalker instance across files must not let one file's
        classes leak into another file's resolution."""
        walker = ASTWalker()
        wrapper = TreeSitterWrapper()

        first = wrapper.parse_string("class Alpha:\n    pass")
        walker.walk(first)

        second = wrapper.parse_string("class Beta:\n    pass")
        result = walker.walk(second)

        assert "Alpha" not in result["classes"]
        assert list(result["classes"].keys()) == ["Beta"]


class TestASTWalkerImportTracking:
    """Tests for `from module import Name` tracking (Batch 3 groundwork)."""

    def test_tracks_simple_from_import(self):
        code = "from repository import Repository\n\nclass Service:\n    pass"
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        assert result["imports"]["Repository"] == ("repository", "Repository")

    def test_tracks_aliased_import(self):
        code = "from repository import Repository as Repo\n\nclass Service:\n    pass"
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        assert result["imports"]["Repo"] == ("repository", "Repository")

    def test_ignores_relative_import_with_no_module(self):
        """`from . import X` has no module string to match a file path
        against - it's recorded as absent rather than guessed at."""
        code = "from . import helpers\n\nclass Service:\n    pass"
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        assert "helpers" not in result["imports"]

    def test_plain_import_not_tracked(self):
        """`import module` (not `from module import Name`) isn't tracked -
        the walker doesn't resolve `module.ClassName()`-style calls yet, so
        there'd be nothing to use it for."""
        code = "import repository\n\nclass Service:\n    pass"
        wrapper = TreeSitterWrapper()
        parsed = wrapper.parse_string(code)
        walker = ASTWalker()
        result = walker.walk(parsed)

        assert result["imports"] == {}
