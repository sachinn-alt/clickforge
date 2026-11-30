# Add Value Validator Callback Parameter to Termui Prompt Function

## Overview
Add a `validator` callback parameter to the `click.prompt()` function to allow custom inline validation of user input values. This empowers developers to validate user-supplied responses in prompts directly without needing to implement a custom `ParamType` subclass or `value_proc` transformation.

## Specification
- `click.prompt()` must accept a new optional keyword parameter `validator: t.Callable[[V], V] | None = None`.
- The `validator` callable receives the processed input value (the result of `value_proc(value)` or type conversion).
- If the validator callable raises `ValueError` or `click.UsageError`, `click.prompt()` must catch the exception, print the error message prefixed with `Error: ` (matching existing `UsageError` handling), and re-prompt the user.
- If validation succeeds (returns normally or returns a modified/validated value), `click.prompt()` returns the validated value normally.
- If `confirmation_prompt` is also enabled, validation happens on the primary input value before the confirmation prompt is requested.

## Examples
```python
def validate_even(value):
    if value % 2 != 0:
        raise ValueError("Value must be even.")
    return value

age = click.prompt("Enter an even number", type=int, validator=validate_even)
```
