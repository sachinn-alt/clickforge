# Add custom ETA formatting callback support to ProgressBar

## Overview
This feature extends the `ProgressBar` class and `progressbar` termui helper function in Click to accept an optional `eta_format_func` callable parameter. This allows developers to customize how the estimated time remaining is formatted and rendered in the progress bar output, giving fine-grained control over ETA displays.

## Public API
- `click.progressbar(iterable=None, length=None, ..., eta_format_func=None)`
- `click._termui_impl.ProgressBar.__init__(..., eta_format_func=None)`

### Parameters
- `eta_format_func`: A callable taking a float representing the remaining time in seconds and returning a `str` (or `None`/empty string if nothing should be displayed, though standard string return values are expected). When `None`, the default time formatting logic is used.

## Behavioral Requirements
1. The `ProgressBar` constructor must accept an `eta_format_func` callable parameter.
2. When `eta_format_func` is provided, `format_eta` must invoke `self.eta_format_func(self.eta)` and return its result instead of the default time formatting logic.
3. When `eta_format_func` is `None`, `ProgressBar` must fall back to its standard default ETA formatting behavior (e.g., `HH:MM:SS` or `Xd HH:MM:SS`).
4. The `progressbar` helper function in `src/click/termui.py` must accept `eta_format_func: t.Callable[[float], str] | None = None` and forward it down to the underlying `ProgressBar` instance.

## Edge Cases & Error Handling
- If `eta_format_func` returns a custom string, it is directly appended to the info bits section whenever `show_eta` and `eta_known` are true and the bar is not finished.
- If `eta_format_func` returns an empty string or standard formatted string, it renders correctly without breaking spacing or templates.

## Examples
```python
import click

def custom_eta(seconds):
    return f"~{int(seconds)}s left"

with click.progressbar(range(10), eta_format_func=custom_eta) as bar:
    for x in bar:
        pass
```
