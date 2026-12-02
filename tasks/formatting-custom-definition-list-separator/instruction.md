# Add customizable separator support for HelpFormatter write_dl method

## Overview
This feature extends `HelpFormatter.write_dl` to accept an optional `separator` string parameter placed between the term and definition columns instead of the default fixed spacing layout.

## Public API
- `HelpFormatter.write_dl(rows: cabc.Iterable[tuple[str, str]], col_max: int = 30, col_spacing: int = 2, separator: str | None = None) -> None`

## Behavioral Requirements
- `HelpFormatter.write_dl` must accept a new optional parameter `separator` defaulting to `None` (which falls back to the existing whitespace / wrapping layout behavior).
- When a custom `separator` is provided, it must be placed between the first column term and the second column definition.
- Table measurement and column width calculations must account for the length of the custom separator or how columns are padded/aligned.
- If `separator` is supplied as a string (e.g. `" : "`), the first column is formatted and padded, followed by the separator, and then the definition column.

## Edge Cases & Error Handling
- If `separator` is `None`, standard spacing and wrapping apply identically to existing Click behavior.
- If `separator` is an empty string `""`, terms and definitions abut directly.
- If `separator` contains ANSI escape sequences or characters, visible length should be correctly accounted for.
- Raises `TypeError` if expected two columns for definition list is violated.

## Examples
```python
formatter = HelpFormatter()
formatter.write_dl([("--foo", "The foo option")], separator=" = ")
```
