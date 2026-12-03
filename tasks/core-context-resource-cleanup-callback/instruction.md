# Add registered context resource cleanup hooks with status reporting

## Overview
This feature introduces explicit context resource cleanup management in Click via the `Context.register_cleanup(callback, priority=0)` method. It allows users and extensions to register arbitrary cleanup functions that execute when a context tears down (closes or exits its managed block). Cleanup callbacks are ordered by integer priority in descending order (higher priority numbers run first), and callbacks with identical priorities execute in LIFO (last-in, first-out) order. If a cleanup callback raises an exception, subsequent cleanup callbacks still execute, and cleanup exceptions are handled gracefully or raised appropriately.

## Public API
- `Context.register_cleanup(callback: t.Callable[..., t.Any], priority: int = 0) -> t.Callable[..., t.Any]`: Registers a cleanup callable with an optional integer priority (default `0`). Higher priority callbacks run first. Equal priority callbacks execute in LIFO order. Returns the registered callback function.

## Behavioral Requirements
- The `Context` class must maintain cleanup callbacks registered through `register_cleanup`.
- When a context exits or closes (`Context.close()` or `Context.__exit__()`), cleanup callbacks are invoked after exiting or during teardown in reverse priority order (highest priority first, LIFO for ties).
- If a cleanup callback raises an exception during execution, all subsequent cleanup callbacks in the queue must still be executed.
- If cleanup callbacks raise exceptions and no other primary exception is active on the context exit, the first encountered exception among the cleanup exceptions is raised.

## Edge Cases & Error Handling
- Multiple cleanup callbacks registered with identical priorities execute in LIFO order.
- If a cleanup callback raises an exception, other pending cleanup callbacks must not be skipped.
- If multiple cleanup callbacks fail, the first raised exception is propagated when no exception was already active.

## Examples
```python
import click

@click.command()
@click.pass_context
def cli(ctx):
    ctx.register_cleanup(lambda: print("cleanup low"), priority=0)
    ctx.register_cleanup(lambda: print("cleanup high"), priority=10)
```
