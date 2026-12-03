# Add mixed stdout and stderr assertion methods to CliRunner result

## Overview
When testing command-line interfaces that write to both standard output (`stdout`) and standard error (`stderr`), verifying the exact chronological interleaving of these streams can be challenging. This feature extends the `Result` class produced by `CliRunner` invocations with assertion methods that allow tests to verify expected output sequences, supporting both exact stream matching and pattern/substring assertions on combined output streams.

## Public API
The following methods are added to the `click.testing.Result` class:

- `assert_output(self, expected: str | bytes, ordered: bool = True) -> None`
  Asserts that the captured mixed stream output matches the expected output. When `ordered=True` (default), the entire output (chronologically mixed `stdout` and `stderr`) must match `expected`. When `ordered=False`, `expected` is checked as a substring/pattern present within the actual output. If `expected` is given as `bytes`, it is decoded using the runner's charset; if given as a `str`, it is compared or searched against `self.output` (normalized line endings).

## Behavioral Requirements
1. The `Result` class MUST provide an `assert_output` method that verifies the chronological interleaving of stdout and stderr streams.
2. When `ordered=True`, if the output does not match the expected string or bytes sequence, an `AssertionError` MUST be raised with the message starting with "Output mismatch.".
3. When `ordered=False`, if the expected string or bytes sequence is not found in the output, an `AssertionError` MUST be raised with the message starting with "Expected output pattern ".
4. The method must handle both `str` and `bytes` inputs transparently, respecting `CliRunner.charset` and decoding with 'replace' error handling for bytes.

## Edge Cases & Error Handling
- If `expected` is of an unsupported type (neither `str` nor `bytes`), a `TypeError` must be raised with the message matching "Expected str or bytes".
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
result.assert_output("err1", ordered=False)
```
