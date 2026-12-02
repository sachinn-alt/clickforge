import click
from click.testing import CliRunner
import pytest

def test_mixed_stream_assertion_happy_path():
    @click.command()
    def cli():
        click.echo("stdout_msg")
        click.echo("stderr_msg", err=True)

    runner = CliRunner()
    result = runner.invoke(cli)
    assert not result.exception
    result.assert_output("stdout_msg\nstderr_msg\n")
    result.assert_output(b"stdout_msg\nstderr_msg\n")

def test_mixed_stream_assertion_mismatch():
    @click.command()
    def cli():
        click.echo("stdout_msg")

    runner = CliRunner()
    result = runner.invoke(cli)
    with pytest.raises(AssertionError, match="Output mismatch"):
        result.assert_output("wrong\n")

def test_mixed_stream_assertion_type_error():
    @click.command()
    def cli():
        click.echo("stdout_msg")

    runner = CliRunner()
    result = runner.invoke(cli)
    with pytest.raises(TypeError, match="Expected str or bytes"):
        result.assert_output(123)  # type: ignore

def test_mixed_stream_assertion_unordered():
    @click.command()
    def cli():
        click.echo("stdout_msg")
        click.echo("stderr_msg", err=True)

    runner = CliRunner()
    result = runner.invoke(cli)
    result.assert_output("stderr_msg", ordered=False)
    with pytest.raises(AssertionError, match="Expected output pattern"):
        result.assert_output("nonexistent", ordered=False)
