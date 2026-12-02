# Add mixed stdout and stderr assertion methods to CliRunner result

## Overview
When testing command-line interfaces that write to both standard output (`stdout`) and standard error (`stderr`), verifying the exact chronological interleaving of these streams can be challenging. This feature extends the `Result` class produced by `CliRunner` invocations with assertion methods that allow tests to verify expected output sequences, supporting both exact stream matching and pattern/substring assertions on combined output streams.

## Public API
The following methods are added to the `click.testing.Result` class:

- `assert_output(self, expected: str | bytes, ordered: bool = True) -> None`
  Asserts that the captured mixed stream output matches the expected output. When `ordered=True` (default), the entire output (chronologically mixed `stdout` and `stderr`) must match `expected`. If `expected` is given as `bytes`, it is decoded using the runner's charset; if given as a `str`, it is compared against `self.output` (normalized line endings).

## Behavioral Requirements
1. The `Result` class MUST provide an `assert_output` method that verifies the chronological interleaving of stdout and stderr streams.
2. When `ordered=True`, if the output does not match the expected string or bytes sequence, an `AssertionError` MUST be raised with a detailed description showing the mismatch.
3. The method must handle both `str` and `bytes` inputs transparently, respecting `CliRunner.charset`.

## Edge Cases & Error Handling
- If `expected` is of an unsupported type, a `TypeError` must be raised.
- If the output streams are empty and a non-empty expectation is provided, an `AssertionError` with a clear mismatch message must be raised.

## Examples
```python
import click
from click.testing import CliRunner

@click.command()
def cli():
    click.echo("out1")
    click.echo("err1", err=True)
    click.echo("out2")

runner = CliRunner()
result = runner.invoke(cli)
result.assert_output("out1\nerr1\nout2\n")
```
