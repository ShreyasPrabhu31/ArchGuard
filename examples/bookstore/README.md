# Bookstore example

A small layered bookstore app, in two versions, to show what ArchGuard catches.

- [`compliant/`](compliant/) follows the intended architecture. ArchGuard finds nothing and exits `0`.
- [`drifted/`](drifted/) is the same app after two "quick" shortcuts. ArchGuard finds them and exits `1`.

Both versions are working Python code, not just files to parse: you can place an order, check stock and list bestsellers.

## The intended architecture

[`architecture.puml`](architecture.puml) splits the app into three layers. Requests flow downward only:

```text
API layer        BookController ──► BookService
                 OrderController ─► OrderService

Service layer    OrderService ────► BookService      (check price, reserve stock)
                 BookService ─────► BookRepository
                 OrderService ────► OrderRepository

Data layer       BookRepository  ──┐
                 OrderRepository ──┴─► inherit from BaseRepository
```

Controllers never touch repositories directly, and the two services only depend on each other in one direction (`OrderService` uses `BookService`, never the reverse).

The inheritance arrows also allow each repository to call its parent class, which is why `super().__init__()` in [`book_repository.py`](compliant/bookstore/data/book_repository.py) isn't flagged.

## Run it

From the repository root, after `pip install -e .`:

```bash
archguard analyze --architecture examples/bookstore/architecture.puml --code examples/bookstore/compliant
```

```text
Analysis complete. 0 violations found.
Violations written to violations.json
```

Exit code `0`. ArchGuard did see every dependency, it just found nothing wrong. The end-to-end test checks all seven are detected, so the zero isn't an extractor that saw nothing.

```bash
archguard analyze --architecture examples/bookstore/architecture.puml --code examples/bookstore/drifted
```

```text
Analysis complete. 6 violations found.
Violations written to violations.json
```

Exit code `1`. The violations are in `violations.json` (use `--output` to write them elsewhere). Add `-v` to see the analysis progress.

## What changed in `drifted/`, and what ArchGuard reports

Two shortcuts, touching three source files (`order_service.py` only gains the helper method the bestseller list calls).

### Shortcut 1: a controller reads straight from the database

[`order_controller.py`](drifted/bookstore/api/order_controller.py) gained a `stock_level` endpoint that calls `BookRepository` directly, skipping `BookService`.

| Violation | From → To | Severity | Confidence |
|---|---|---|---|
| `DIRECT_VIOLATION` | `OrderController → BookRepository` | high | high |

The entry in `violations.json`:

```json
{
  "type": "DIRECT_VIOLATION",
  "source_class": "OrderController",
  "target_class": "BookRepository",
  "violation_path": ["OrderController → BookRepository"],
  "severity": "high",
  "confidence": "high"
}
```

**Fix:** add a `stock_level` method to `BookService` and have the controller call that.

### Shortcut 2: the catalog service calls back into ordering

[`book_service.py`](drifted/bookstore/services/book_service.py) gained a bestseller list that asks `OrderService` how many copies sold. But `OrderService` already calls `BookService`, so the two now depend on each other.

| Violation | From → To | Severity | Confidence |
|---|---|---|---|
| `DIRECT_VIOLATION` | `BookService → OrderService` | high | medium |
| `CIRCULAR_DEPENDENCY` | `BookService ↔ OrderService` | critical | high* |
| `TRANSITIVE_VIOLATION` | `BookController → OrderService` | medium | high* |
| `TRANSITIVE_VIOLATION` | `BookController → OrderRepository` | medium | high* |
| `TRANSITIVE_VIOLATION` | `BookService → OrderRepository` | medium | high* |

The transitive violations are knock-on effects: through the new call, `BookController` can now reach ordering code the architecture never connected it to.

**Fix:** move the bestseller list somewhere that's allowed to depend on both, such as `OrderService` itself or a new reporting service. All five violations go away together.

## Why one violation is only "medium" confidence

Every violation records how sure ArchGuard is about the call behind it:

- **High:** the dependency is stated in the code. `OrderController`'s `books: BookRepository` parameter is type-annotated.
- **Medium:** the dependency is inferred. `BookService` can't import or annotate `OrderService` without a circular import, so its `order_service` parameter has no type. ArchGuard infers the class from the parameter name, and `OrderService` is the only class with that name in the project.

\* **Known limitation:** the circular and transitive violations are built on that same inferred call, but currently report `high` because they don't yet inherit confidence from the calls they depend on.

## Using it in CI

The exit codes let a CI job fail when the code drifts from the architecture:

| Exit code | Meaning |
|---|---|
| `0` | No violations |
| `1` | Violations found |
| `2` | Error (missing file, invalid architecture, code that doesn't parse) |

For example, as a GitHub Actions step:

```yaml
- run: archguard analyze --architecture docs/architecture.puml --code src/
```

## Explanations with Gemini (optional)

Add `--explain` to have Gemini explain each violation and suggest a fix. It needs a Gemini API key, passed with `--api-key` or set as `GEMINI_API_KEY`. Without a key, ArchGuard still reports the violations and logs a warning that explanations were skipped.

## Keeping this example honest

[`tests/e2e/test_bookstore_example.py`](../../tests/e2e/test_bookstore_example.py) runs ArchGuard on both versions and checks the exact results described here, and CI runs it on every pull request. If the example and ArchGuard's behavior ever diverge, that test fails.
