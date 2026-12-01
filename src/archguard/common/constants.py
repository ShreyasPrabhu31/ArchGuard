"""Global constants for ArchGuard."""

# Supported languages
SUPPORTED_LANGUAGES = ["python"]
PLANNED_LANGUAGES = ["java", "go", "rust", "typescript"]

# Violation types
VIOLATION_TYPES = {
    "DIRECT_VIOLATION": "Direct call to prohibited class",
    "TRANSITIVE_VIOLATION": "Call through prohibited intermediate class",
    "LAYER_BYPASS": "Skipping required architectural layer",
    "CIRCULAR_DEPENDENCY": "Circular dependency detected",
}

# How a MethodCall's target class was determined. Ordered roughly from most
# to least trustworthy; "unresolved" calls are excluded from violation
# detection entirely rather than reported at low confidence.
RESOLUTION_METHODS = (
    "explicit",              # Manually constructed fact (not produced by the walker)
    "direct_self",           # self.method() within the same class
    "type_annotated",        # Dependency resolved via a constructor type annotation
    "direct_instantiation",  # self.x = SomeClass() observed directly
    "super_call",            # super().method() resolved to a sole base class
    "class_name_reference",  # ClassName.method() where ClassName is a known class
    "cross_file_import",     # Resolved via a `from module import ClassName` in the same file
    "heuristic_param_name",  # Dependency guessed from an exactly-matching param name
    "fuzzy_match",           # Guess resolved via a unique (unambiguous) substring match
    "cross_file_unique_name",# Guess resolved because exactly one file defines that class name
    "unresolved",            # No reliable signal; excluded from violation checks
)

RESOLUTION_CONFIDENCE = {
    "explicit": "high",
    "direct_self": "high",
    "type_annotated": "high",
    "direct_instantiation": "high",
    "super_call": "high",
    "class_name_reference": "high",
    "cross_file_import": "high",
    "heuristic_param_name": "medium",
    "fuzzy_match": "low",
    "cross_file_unique_name": "medium",
    "unresolved": "none",
}

# Architecture edge relation types (Phase 1). "calls" is the long-standing
# default used throughout hand-constructed ArchitectureEdge instances and
# tests; the PlantUML parser now also emits the more specific UML terms.
RELATION_TYPES = (
    "calls",         # Legacy/generic default (equivalent to "dependency")
    "dependency",    # --> or ..> : source calls/depends on target
    "inheritance",   # <|-- or --|> : source (subclass) extends target (superclass)
    "realization",   # <|.. or ..|> : source implements target (interface)
    "composition",   # *-- or --* : source owns target (strong ownership)
    "aggregation",   # o-- or --o : source has target (weak ownership)
)

# Inheritance and realization are type relationships (is-a), not usage
# permissions - a subclass calling its own inherited methods isn't "calling
# into" the superclass in the sense a dependency arrow constrains. Only
# relations that represent genuine usage/ownership grant call permission in
# Phase 3's constraint checking.
PERMISSION_GRANTING_RELATIONS = frozenset({"calls", "dependency", "composition", "aggregation"})

# Log levels
LOG_LEVELS = {
    "DEBUG": 10,
    "INFO": 20,
    "WARNING": 30,
    "ERROR": 40,
    "CRITICAL": 50,
}

# Default configuration
DEFAULT_CONFIG = {
    "max_trace_depth": 10,
    "timeout_seconds": 300,
    "max_violations": 1000,
    "include_transitive": True,
}
