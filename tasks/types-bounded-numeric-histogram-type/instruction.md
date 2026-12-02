# Add a Bounded Integer Range Type with Step Size Validation

## Overview
This feature introduces a specialized integer parameter type, `IntStepRange`, which extends `IntRange`. In addition to validating that an input integer falls within a minimum and maximum boundary, `IntStepRange` validates that the integer is an exact multiple of a specified step size relative to the minimum boundary (or zero if no minimum is specified).

## Public API
- Module: `click.types` (exported at top-level in `click` and `click.types`).
- Class: `IntStepRange` inheriting from `IntRange`.
- Constructor signature:
  ```python
  def __init__(
      self,
      min: int | None = None,
      max: int | None = None,
      min_open: bool = False,
      max_open: bool = False,
      clamp: bool = False,
      step: int = 1,
  ) -> None:
  ```
- Attributes & Methods:
  - `step`: `int` representing the step constraint (must be positive).
  - Inherits all methods and properties from `IntRange`, overriding range description, range validation, and info dictionaries.

## Behavioral Requirements
1. `IntStepRange` must accept `min`, `max`, `min_open`, `max_open`, `clamp`, and `step` parameters during initialization.
2. The `step` parameter must be a positive integer (greater than zero); if `step <= 0`, a `ValueError` must be raised during initialization.
3. Conversion must validate range constraints as inherited from `IntRange`.
4. Conversion must validate step constraints: the parsed integer minus the base boundary (or `0` if `min` is `None`) must be evenly divisible by `step` (`(rv - base) % step == 0`).
5. If the step validation fails, conversion must fail with a descriptive `BadParameter` error.
6. The generated metavar and help strings (`_describe_range` or info dict representation) must accurately describe the numeric range and step constraint (e.g. including step information if applicable or handled cleanly).

## Edge Cases & Error Handling
- Non-integer input or values outside the `min`/`max` range raise `BadParameter` via standard `IntRange` behavior.
- Values within `min`/`max` but violating step constraints (e.g. `min=0`, `step=5`, value `3`) raise `BadParameter` with a message indicating the value does not match the required step multiple/range.
- Clamping interacts with step bounds or operates correctly according to `IntRange` logic.

## Examples
```python
import click

@click.command()
@click.option("--count", type=click.IntStepRange(min=0, max=100, step=5))
def cli(count):
    click.echo(f"Count: {count}")
```
