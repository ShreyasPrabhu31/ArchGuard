# ArchGuard

[![Tests](https://github.com/ShreyasPrabhu31/ArchGuard/actions/workflows/tests.yml/badge.svg)](https://github.com/ShreyasPrabhu31/ArchGuard/actions/workflows/tests.yml)

ArchGuard is a course project prototype for detecting architectural drift in Python code. You describe the intended architecture as a PlantUML diagram; ArchGuard extracts the dependencies actually present in the code, compares the two graphs, and reports every call that breaks the architecture. Optionally, a language model then explains each violation and suggests a fix.

It is a neuro-symbolic system: the symbolic part (Phases 1–3) decides what is a violation, deterministically. The neural part (Phase 4, Google Gemini) only explains violations that were already found, and never decides on its own.

## Quick Start

```bash
pip install -e .
archguard analyze --architecture examples/bookstore/architecture.puml --code examples/bookstore/drifted
```

```text
Analysis complete. 6 violations found.
Violations written to violations.json
```

The [bookstore example](examples/bookstore/) walks through that output: what each violation means, how confident ArchGuard is about it, and how to fix it.

## How It Works

| Phase | Input → Output | What it does |
|---|---|---|
| 1. Symbolic Brain | PlantUML → architecture graph | Parses layers (`package` blocks), classes, and relationships: dependency (`-->`, `..>`), composition (`*--`), aggregation (`o--`), inheritance (`<\|--`) and realization (`<\|..`). |
| 2. Code Abstraction | Python source → implementation graph | Walks each file's AST and records which class calls which, resolving each call target and recording how confidently it was resolved. |
| 3. Logic Engine | both graphs → violations | Reports direct violations, transitive violations and circular dependencies. |
| 4. Neuro-Symbolic Handoff | violations → explanations | Sends violations to Gemini for plain-language explanations and fix suggestions (optional). |

### What counts as a violation

- **Direct violation**: class A calls class B, but the architecture has no arrow from A to B.
- **Transitive violation**: A can reach C through other classes, but *every* route there passes through at least one forbidden call. If any fully permitted route exists, it is not a violation.
- **Circular dependency**: classes that depend on each other in a cycle. Large clusters with more than 50 distinct cycles are reported once as a whole cluster rather than cycle by cycle.

A class calling its own methods is never a violation. A subclass may call its parent when the architecture declares that inheritance (e.g. `super().__init__()`); the parent may not call the child.

### Confidence

Each violation carries a `confidence` reflecting how the call behind it was identified:

- **high**: stated in the code (a type annotation, `self.x = SomeClass()`, an explicit import, a `super()` call).
- **medium**: inferred from naming, such as an unannotated `order_service` parameter matching the only class named `OrderService`.
- **low**: inferred from a looser name match that was still unambiguous.

Calls ArchGuard can't resolve at all are never reported as violations: asserting a violation from a guess would mean presenting a guess as fact.

## Installation

Requires Python 3.10 or newer. CI tests every change on Python 3.10, 3.11 and 3.12.

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -e ".[dev]"         # or `pip install -e .` without the dev tools
```

This installs the `archguard` command.

## Usage

### Command line

```bash
# Check code (a file or a directory) against an architecture
archguard analyze --architecture arch.puml --code src/

# Write the results somewhere other than ./violations.json
archguard analyze --architecture arch.puml --code src/ --output reports/drift.json

# Show progress (-v) or full debug output (-vv)
archguard -v analyze --architecture arch.puml --code src/

# Parse an architecture and export it as JSON
archguard export-architecture --architecture arch.puml --output architecture.json
```

`python -m archguard ...` works the same way as the installed command.

Results go to stdout and logs to stderr. By default only warnings and errors are logged.

**Exit codes**, for failing a CI build when code drifts from its architecture:

| Code | Meaning |
|---|---|
| `0` | No violations |
| `1` | Violations found |
| `2` | Error: missing file, invalid architecture, or code that doesn't parse |

**Optional flags for `analyze`:**

- `--explain`: ask Gemini to explain each violation and suggest a fix. Needs an API key via `--api-key` or the `GEMINI_API_KEY` environment variable. If the key is missing or the API fails, the violations are still reported and the explanations are skipped with a warning.
- `--cache` / `--cache-dir`: cache each file's extraction results, keyed by file content, so unchanged files aren't re-parsed on the next run.

### Python API

```python
from archguard.core import ArchGuard

referee = ArchGuard()
referee.load_architecture("examples/bookstore/architecture.puml")
violations, explanations = referee.analyze("examples/bookstore/drifted")

for v in sorted(violations, key=lambda v: (v.type, v.source_class, v.target_class)):
    print(f"{v.type:21} {v.source_class} -> {v.target_class} (confidence: {v.confidence})")

referee.export_violations("violations.json", violations)
```

`analyze()` also accepts `explain=True`, `api_key=...`, `use_cache=True`, `cache_dir=...` and `max_workers=...` (parallel extraction for larger projects).

Each phase can also be used on its own:

```python
from pathlib import Path

from archguard.phase1_symbolic_brain.plantuml_parser import PlantUMLParser
from archguard.phase1_symbolic_brain.graph_builder import GraphBuilder
from archguard.phase2_code_abstraction.extractors.python_extractor import PythonExtractor
from archguard.phase2_code_abstraction.code_graph_builder import CodeGraphBuilder
from archguard.phase3_logic_engine.violation_detector import ViolationDetector

architecture = GraphBuilder.build_from_parsed(
    PlantUMLParser().parse("examples/bookstore/architecture.puml")
)
files = [str(p) for p in sorted(Path("examples/bookstore/drifted").rglob("*.py"))]
implementation = CodeGraphBuilder.build_from_extracted(PythonExtractor().extract_from_files(files))

violations = ViolationDetector.detect(architecture, implementation)
```

## Repository Layout

```text
ArchGuard/
  src/archguard/
    cli.py                    `archguard` command: argument parsing, exit codes
    core.py                   ArchGuard class: runs the four phases end to end
    common/                   Shared exceptions, constants, logging, graph helpers
    phase1_symbolic_brain/    PlantUML parser, architecture models and graph
    phase2_code_abstraction/  AST walker, extractors, extraction cache, implementation graph
    phase3_logic_engine/      Constraint checking, violation detection, reports
    phase4_neuro_symbolic/    Gemini client, prompt generator, response parsing
  examples/bookstore/         Runnable example: a compliant and a drifted version of one app
  tests/
    unit/                     Per-module tests
    integration/              Phase-to-phase tests
    e2e/                      Full pipeline on the bookstore example
    fixtures/                 Sample architectures and Python files
  .github/workflows/          CI: runs the test suite on Python 3.10–3.12
```

## Running Tests

```bash
pytest
```

The same suite runs in GitHub Actions on every pull request and every push to `main`, across Python 3.10, 3.11 and 3.12. The badge at the top shows the latest result on `main`.

## Design Decisions

### PlantUML as the architecture input

PlantUML is text-based, version-control friendly, and easy to keep next to the code, so an architecture diagram becomes a lightweight knowledge base.

Effect: the parser is regex-based and single-pass, which keeps it simple and fast. The tradeoff is that it supports the PlantUML constructs covered by the parser and its tests, not the full PlantUML grammar.

### Graphs as the shared representation

Both the intended architecture and the implementation are directed graphs: nodes are classes, edges are allowed or observed dependencies.

Effect: violation checks are deterministic graph operations, so results are predictable and easy to trace. The tradeoff is that results are only as good as the two graphs. A dependency ArchGuard can't see can't be checked.

### Confidence instead of silent guessing

When ArchGuard can't be certain which class a call targets, it records how it decided (annotation, import, name match) rather than presenting every resolution as equally certain. Ambiguous guesses, where several classes could match, are marked unresolved instead of picking one, and unresolved calls are never reported as violations.

Effect: fewer false positives and an honest confidence signal per violation. The tradeoff is lower recall on code without type annotations or with ambiguous naming.

### Python `ast` instead of Tree-sitter

`tree-sitter` is a dependency, but Python source is parsed with Python's built-in `ast` module, which is exact for Python and needs no grammar setup. Extractors implement a common `Extractor` interface (`phase2_code_abstraction/extractors/base.py`), so other languages can be added without changing the rest of the pipeline.

Effect: accurate Python support today. The tradeoff is that Python is currently the only supported language.

### Deterministic detection before neural explanation

The symbolic phases decide what is a violation. The language model only explains violations already found, and its responses are constrained to a JSON schema.

Effect: detection is deterministic and doesn't depend on API availability, latency or cost. Phase 4 is optional and fails soft: an API failure never discards the violations Phases 1–3 found.

### Modular phases

The project is split into four phases with typed hand-offs between them, so each can be developed and tested separately, and `core.py` connects them into one workflow.

## Known Limitations

- **Python only.** Other languages would need their own `Extractor` implementation.
- **Static analysis only.** Runtime dispatch, reflection, dependency-injection containers, configuration-driven calls, dynamic imports, wildcard imports (`from x import *`) and qualified calls like `module.ClassName()` aren't seen.
- **One node per class name.** The architecture has no notion of modules, so two classes with the same name in different modules are treated as one (ArchGuard logs a warning when this happens).
- **Derived confidence.** Transitive and circular violations don't yet inherit confidence from the inferred calls they're built on, so they can report `high` when the underlying call was only `medium`.
- **No baseline or suppression.** There is not yet a way to accept existing violations so only new ones are reported, or to suppress a specific one.
- **Violation locations are partial.** Violations don't record the file they occur in yet.
- **Fix suggestions are text.** Phase 4 suggests fixes in prose, not as code patches.
- **Partial PlantUML support.** Only the constructs listed in "How It Works" are parsed.
- **Limited evaluation.** Tested on fixtures and the bookstore example, not on large real-world codebases.
- **CI runs tests only.** Formatting (`black`, `isort`) and type checks (`mypy`) aren't enforced yet.

## Academic Context

ArchGuard was developed for a knowledge-based AI course project. The project demonstrates:

- Knowledge representation through architecture graphs.
- Constraint checking over symbolic graph structures.
- The neuro-symbolic pattern of symbolic detection followed by neural explanation.
- Practical lessons about where deterministic methods are useful in AI-assisted software engineering workflows.

## Code Authorship and External Code

The project code in `src/archguard`, `tests` and `examples` is project implementation code. External code is used through normal Python package dependencies, including NetworkX, pytest, and Google's `google-genai` client library. No third-party source files are intentionally vendored into this repository.

## Disclaimer About Claims, Assumptions, and Missing Work

This repository should be described as a prototype, not a production-ready tool. The central assumption is that the intended architecture can be represented as a reasonably complete PlantUML dependency graph, and that architectural drift can be detected by comparing explicit implementation dependencies against that graph. If the specification is incomplete, outdated, or too abstract, ArchGuard may report misleading violations or miss real design problems.

The implementation assumes Python source code and mostly explicit call relationships. It has not been evaluated on large repositories, multi-language projects or framework-specific dependency injection, and there have been no developer studies of whether its explanations improve comprehension. Claims about scalability, false-positive rates and usefulness should be limited to the tested fixture and example settings unless further experiments are added.

The Gemini explanation layer is implemented, but its output depends on the model and is not deterministic. Any project paper or presentation should distinguish the deterministic symbolic detection from the model-generated explanations.
