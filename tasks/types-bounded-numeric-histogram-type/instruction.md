# Add a bounded integer range type with step size validation

## Overview
This feature introduces `click.IntStepRange`, a specialized parameter type subclassing `click.IntRange`. It validates that parsed integer values fall within a specified minimum and maximum range (supporting open/closed boundaries and clamping) and additionally enforces that the input integer is an exact multiple of a given step size relative to the minimum boundary (or zero if no minimum is specified).

## Public API
- `click.IntStepRange`: Class available at the top-level `click` module and in `click.types`.
- Constructor parameters:
  - `min`: `int | None` (default: `None`)
  - `max`: `int | None` (default: `None`)
  - `min_open`: `bool` (default: `False`)
  - `max_open`: `bool` (default: `False`)
  - `clamp`: `bool` (default: `False`)
  - `step`: `int` (default: `1`)

## Behavioral Requirements
- `IntStepRange` must accept `min`, `max`, `min_open`, `max_open`, `clamp`, and `step` during initialization.
- Initializing `IntStepRange` with a `step` less than or equal to `0` must raise a `ValueError` with the message ``"Step must be greater than 0."``.
- Conversion must first inherit range validation from `IntRange`. If the value is within range, it must then verify that ``(rv - base) % self.step == 0``, where `base` is `self.min` if `self.min is not None` else `0`.
- If step size validation fails, conversion must fail with a descriptive `BadParameter` error using the message: `_{ "{value} is not a valid step multiple of {step}." }.format(value=rv, step=self.step)`.
- The name of the type (`name`) must be set to ``"integer step range"``.

## Edge Cases & Error Handling
- Passing non-integer values raises standard integer parsing errors from `IntParamType`.
- Values outside the `min`/`max` bounds fail or clamp according to base `IntRange` rules before step validation.
- Step sizes `<= 0` raise `ValueError` immediately upon instantiation.
- Testing with step `1` (or verifying base behavior when step `1` is used) correctly accepts all integers within bounds.

## Examples
```python
import click

@click.command()
@click.option("--count", type=click.IntStepRange(min=0, max=10, step=2))
def cli(count):
    click.echo(f"Count: {count}")
```
