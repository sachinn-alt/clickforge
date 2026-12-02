# Add registered context resource cleanup hooks with status reporting

## Overview
Introduce a new method on the `Context` class named `register_cleanup` that allows registering explicit cleanup functions with priority ordering. These cleanup callbacks execute upon context closure (i.e. when the context exits or closes), ensuring robust lifecycle resource management. If any cleanup callbacks raise exceptions, subsequent cleanup callbacks must still be executed, and any cleanup exceptions are aggregated or raised appropriately if no primary exception occurred.

## Public API
- `Context.register_cleanup(callback, priority=0)`
  - Registers a callable resource cleanup function with an optional integer `priority` (default `0`).
  - Higher priority values execute first. For callbacks sharing the same priority, LIFO (last-in, first-out) order is respected.
  - Returns the registered `callback` function.

## Behavioral Requirements
- Context must support `register_cleanup(callback, priority=0)` accepting callables.
- When context closes or exits, registered cleanup callbacks are invoked in reverse priority order (highest priority first, then LIFO for ties).
- If a cleanup callback raises an exception, subsequent callbacks must still be executed.
- If cleanup callbacks raise exceptions and no active exception is being handled during context teardown, the first raised cleanup exception is raised (or exceptions are properly managed).

## Edge Cases & Error Handling
- Multiple failing cleanup callbacks: all callbacks must be invoked regardless of whether prior ones raise exceptions.
- Reused contexts or multiple context exits: cleanup lists are properly reset upon context close.

## Examples
```python
@click.command()
@click.pass_context
def cli(ctx):
    ctx.register_cleanup(lambda: cleanup_db(), priority=10)
    ctx.register_cleanup(lambda: close_file(), priority=0)
```
