"""AST walker for Phase 2: Code Abstraction.

Walks Python AST to extract class definitions, method definitions, and method calls.
"""

import ast
from typing import Dict, List, Optional, Set, Tuple

from archguard.common.logger import get_logger

logger = get_logger(__name__)


class ASTWalker:
    """Walks Abstract Syntax Tree to extract architectural facts.

    Extracts:
    - Class definitions with base classes
    - Method definitions within classes
    - Method calls between classes
    """

    def __init__(self):
        """Initialize AST walker."""
        self.classes: Dict[str, Dict] = {}
        self.calls: List[Dict] = []
        self.current_class: Optional[str] = None
        self.current_method: Optional[str] = None
        # Track injected dependencies: {class_name: {attr_name: (guessed_class, resolution_method)}}
        self.class_dependencies: Dict[str, Dict[str, Tuple[str, str]]] = {}
        # Track `from module import Name [as local_name]`: {local_name: (module, original_name)}
        self.imports: Dict[str, Tuple[str, str]] = {}
        logger.info("AST walker initialized")

    def walk(self, parsed_tree) -> Dict:
        """Walk parse tree and extract facts.

        Args:
            parsed_tree: ParsedTree object from TreeSitterWrapper

        Returns:
            Dictionary with 'classes', 'calls', and 'imports' keys
        """
        # Reset state so results reflect only this tree. Without this, reusing
        # one ASTWalker across multiple files (as PythonExtractor.extract_from_files
        # does) would leak prior files' classes into this file's resolution —
        # e.g. making an ambiguous fuzzy-match look falsely unique, or vice versa.
        self.classes = {}
        self.calls = []
        self.class_dependencies = {}
        self.imports = {}
        self.current_class = None
        self.current_method = None

        root = parsed_tree.get_root_node()
        self._extract_imports(root)
        self._walk_node(root)

        # Post-process: only now do we know every class defined in this file,
        # so tentative guesses can be checked against real class names.
        self._finalize_resolutions()

        return {
            "classes": self.classes,
            "calls": self.calls,
            "imports": self.imports,
        }

    def _extract_imports(self, root: ast.AST) -> None:
        """Record `from module import Name` statements.

        This is what lets a later cross-file resolution step (see
        PythonExtractor.extract_from_files) tell whether a name this file
        couldn't resolve locally was actually imported from one of the other
        files being analyzed. Plain `import module` isn't tracked - the
        walker doesn't resolve `module.ClassName()`-style qualified calls
        today, so there'd be nothing to use it for yet.
        """
        for node in ast.walk(root):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    local_name = alias.asname or alias.name
                    self.imports[local_name] = (node.module, alias.name)

    def _finalize_resolutions(self) -> None:
        """Reconcile tentative call-target guesses against the now-complete class set.

        Two things happen here, both intentionally conservative:
        - A "heuristic_param_name" guess that doesn't exactly match a known
          class falls back to a substring match only if exactly one class
          qualifies. An ambiguous guess (zero or multiple candidates) becomes
          "unresolved" rather than silently picking one — the whole point is
          that this ambiguity gets *more* likely as the class count grows, so
          guessing here would get less trustworthy over time, not more.
        - A call already tagged "unresolved" (e.g. `SomeClass.static_method()`)
          gets upgraded if its target happens to be an exact, real class name —
          that's not a guess, it's an unambiguous reference.
        """
        known_classes = set(self.classes.keys())

        for call in self.calls:
            resolution_method = call.get("resolution_method")
            target_class = call.get("target_class")

            if resolution_method == "heuristic_param_name":
                if target_class in known_classes:
                    continue
                candidates = [
                    cls for cls in known_classes
                    if target_class and (
                        target_class.lower() in cls.lower() or cls.lower() in target_class.lower()
                    )
                ]
                if len(candidates) == 1:
                    logger.debug(f"Resolved unique fuzzy match: {target_class} -> {candidates[0]}")
                    call["target_class"] = candidates[0]
                    call["resolution_method"] = "fuzzy_match"
                else:
                    call["resolution_method"] = "unresolved"

            elif resolution_method == "unresolved" and target_class in known_classes:
                call["resolution_method"] = "class_name_reference"

    def _lookup_dependency(
        self, class_name: str, attr_name: str, _visited: Optional[Set[str]] = None
    ) -> Optional[Tuple[str, str]]:
        """Look up a tracked dependency, walking up the inheritance chain.

        A subclass that doesn't override `__init__` still has access to
        attributes its base class assigned (e.g. `self.cache` set in a base
        class's `__init__`), so a plain per-class lookup would miss it.

        Args:
            class_name: Class to search, then its ancestors
            attr_name: Attribute name to resolve
            _visited: Internal cycle guard

        Returns:
            (guessed_class, resolution_method) tuple, or None if untracked
        """
        if _visited is None:
            _visited = set()
        if class_name in _visited:
            return None
        _visited.add(class_name)

        dep = self.class_dependencies.get(class_name, {}).get(attr_name)
        if dep:
            return dep

        for base in self.classes.get(class_name, {}).get("base_classes", []):
            found = self._lookup_dependency(base, attr_name, _visited)
            if found:
                return found

        return None

    def _walk_node(self, node: ast.AST) -> None:
        """Recursively walk AST nodes.

        Args:
            node: Current AST node to process
        """
        if isinstance(node, ast.ClassDef):
            self._extract_class(node)
        elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
            if self.current_class:
                self._extract_method(node)

        # Recursively walk children
        for child in ast.iter_child_nodes(node):
            self._walk_node(child)

    def _extract_class(self, node: ast.ClassDef) -> None:
        """Extract a class definition.

        Args:
            node: ClassDef AST node
        """
        class_name = node.name
        base_classes = [self._get_name(base) for base in node.bases]
        base_classes = [b for b in base_classes if b is not None]

        logger.debug(f"Extracting class: {class_name}")

        # Save current context
        prev_class = self.current_class
        self.current_class = class_name

        # Store class definition
        self.classes[class_name] = {
            "name": class_name,
            "line_number": node.lineno,
            "base_classes": base_classes,
            "methods": {}
        }

        # Initialize dependency tracking for this class
        self.class_dependencies[class_name] = {}

        # Extract __init__ method to identify injected dependencies
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name == "__init__":
                    self._extract_init_dependencies(child, class_name)

        # Extract methods in this class
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._extract_method(child)
            # Also walk for nested class definitions and calls
            self._walk_node(child)

        # Extract calls within the class body
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                self._extract_call(child)

        # Restore previous context
        self.current_class = prev_class

    def _extract_init_dependencies(self, init_node: ast.FunctionDef, class_name: str) -> None:
        """Extract dependencies injected via __init__ method.

        Two patterns are recognized, in order of trust:
        - `self.x = param` where `param` has a type annotation on the
          constructor: the annotation names the real class directly.
        - `self.x = SomeClass()`: a direct instantiation names the real
          class directly too, just as reliably as an annotation.
        Anything else (an unannotated `self.x = param`) is a deterministic
        but unverified guess, reconciled later in `_finalize_resolutions`.

        Args:
            init_node: __init__ method FunctionDef node
            class_name: Name of the class
        """
        param_annotations = {
            arg.arg: self._get_name(arg.annotation)
            for arg in init_node.args.args
            if arg.annotation is not None
        }

        for node in ast.walk(init_node):
            if isinstance(node, ast.Assign):
                # Check if it's self.attribute = something
                for target in node.targets:
                    if isinstance(target, ast.Attribute):
                        if isinstance(target.value, ast.Name) and target.value.id == "self":
                            attr_name = target.attr

                            if isinstance(node.value, ast.Name):
                                assigned_to = node.value.id
                                if assigned_to == "self":
                                    continue

                                annotation = param_annotations.get(assigned_to)
                                if annotation:
                                    dep = (annotation, "type_annotated")
                                else:
                                    # Convert param name to class name
                                    # E.g., service_a -> ServiceA, repo -> Repo
                                    dep = (
                                        self._param_name_to_class_name(assigned_to),
                                        "heuristic_param_name",
                                    )
                                self.class_dependencies[class_name][attr_name] = dep
                                logger.debug(
                                    f"Tracked dependency: {class_name}.{attr_name} -> {dep}"
                                )

                            elif isinstance(node.value, ast.Call) and isinstance(
                                node.value.func, ast.Name
                            ):
                                # self.x = SomeClass() - unambiguous, no guessing needed
                                dep = (node.value.func.id, "direct_instantiation")
                                self.class_dependencies[class_name][attr_name] = dep
                                logger.debug(
                                    f"Tracked dependency: {class_name}.{attr_name} -> {dep}"
                                )

    def _param_name_to_class_name(self, param_name: str) -> str:
        """Convert parameter name to likely class name.

        E.g.:
        - service_a -> ServiceA
        - repo -> Repo
        - user_service -> UserService
        - repository -> Repository

        Args:
            param_name: Parameter name (typically lowercase or snake_case)

        Returns:
            Likely class name (PascalCase)
        """
        # Split by underscore
        parts = param_name.split('_')
        # Capitalize each part and join
        class_name = ''.join(part.capitalize() for part in parts)
        return class_name

    def _extract_method(self, node: ast.FunctionDef) -> None:
        """Extract a method definition.

        Args:
            node: FunctionDef AST node
        """
        if not self.current_class:
            return

        method_name = node.name
        logger.debug(f"Extracting method: {self.current_class}.{method_name}")

        # Store method within class
        if self.current_class not in self.classes:
            self.classes[self.current_class] = {
                "name": self.current_class,
                "line_number": 0,
                "base_classes": [],
                "methods": {}
            }

        self.classes[self.current_class]["methods"][method_name] = {
            "name": method_name,
            "line_number": node.lineno
        }

        # Save method context for call extraction
        prev_method = self.current_method
        self.current_method = method_name

        # Extract calls within this method
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                self._extract_call(child)

        self.current_method = prev_method

    def _extract_call(self, node: ast.Call) -> None:
        """Extract a method call.

        Args:
            node: Call AST node
        """
        if not self.current_class or not self.current_method:
            return

        target_class, target_method, resolution_method = self._parse_call_target(node)

        if target_class:
            logger.debug(
                f"Extracting call: {self.current_class}.{self.current_method} "
                f"-> {target_class}.{target_method or '?'} ({resolution_method})"
            )

            self.calls.append({
                "source_class": self.current_class,
                "source_method": self.current_method,
                "target_class": target_class,
                "target_method": target_method,
                "call_type": "instance",
                "line_number": node.lineno,
                "resolution_method": resolution_method,
            })

    def _parse_call_target(self, node: ast.Call) -> Tuple[Optional[str], Optional[str], str]:
        """Parse a call node to extract target class, method, and how confident we are.

        Handles patterns:
        - self.method() -> (current_class, method, "direct_self")
        - super().method() -> (base_class, method, "super_call") if unambiguous
        - obj.method() -> resolved via tracked dependency, or "unresolved" with
          the variable name kept only as a debugging hint, never as a fact
        - method() -> (None, method, "unresolved") — module-level function, not a class

        Args:
            node: Call AST node

        Returns:
            (target_class, target_method, resolution_method). target_class is
            None only when there's no usable hint at all (dropped by the caller).
        """
        if isinstance(node.func, ast.Attribute):
            attr_name = node.func.attr  # method name

            # super().method()
            if (
                isinstance(node.func.value, ast.Call)
                and isinstance(node.func.value.func, ast.Name)
                and node.func.value.func.id == "super"
            ):
                base_classes = self.classes.get(self.current_class, {}).get("base_classes", [])
                if len(base_classes) == 1:
                    return (base_classes[0], attr_name, "super_call")
                # Ambiguous (multiple inheritance) or no known base - can't guess which
                return (None, attr_name, "unresolved")

            if isinstance(node.func.value, ast.Name):
                obj_name = node.func.value.id

                if obj_name == "self":
                    return (self.current_class, attr_name, "direct_self")

                dep = self._lookup_dependency(self.current_class, obj_name)
                if dep:
                    return (dep[0], attr_name, dep[1])

                # Untracked object (e.g. `SomeClass.static_method()`, or a
                # local variable) - keep the name as a hint only.
                return (obj_name, attr_name, "unresolved")

            elif isinstance(node.func.value, ast.Attribute):
                # Chained: self.something.method()
                base_attr = node.func.value
                if isinstance(base_attr.value, ast.Name) and base_attr.value.id == "self":
                    attr_obj = base_attr.attr
                    target_method = attr_name

                    dep = self._lookup_dependency(self.current_class, attr_obj)
                    if dep:
                        return (dep[0], target_method, dep[1])

                    return (attr_obj, target_method, "unresolved")

                # Deeper chain (obj.something.method()) - no tracking for this
                base_obj = self._get_attribute_base(node.func.value)
                if base_obj:
                    return (base_obj, attr_name, "unresolved")

        elif isinstance(node.func, ast.Name):
            # Direct function call: method()
            # This is a module-level function, not a class method
            return (None, node.func.id, "unresolved")

        return (None, None, "unresolved")

    def _get_name(self, node: ast.AST) -> Optional[str]:
        """Get name from various AST node types.

        Args:
            node: AST node

        Returns:
            Name as string or None
        """
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Attribute):
            return node.attr
        elif isinstance(node, ast.Subscript):
            return self._get_name(node.value)
        return None

    def _get_attribute_base(self, node: ast.Attribute) -> Optional[str]:
        """Get the base name of an attribute chain.

        Args:
            node: Attribute AST node

        Returns:
            Base name or None
        """
        if isinstance(node.value, ast.Name):
            return node.value.id
        elif isinstance(node.value, ast.Attribute):
            return self._get_attribute_base(node.value)
        return None
