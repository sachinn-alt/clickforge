import pytest
import click


def test_prompt_validator_success(runner):
    @click.command()
    def cli():
        val = click.prompt("Enter even number", type=int, validator=lambda x: x if x % 2 == 0 else (lambda: _raise(ValueError("Must be even")))())
        click.echo(f"Got: {val}")

    def _raise(e):
        raise e

    result = runner.invoke(cli, input="3\n4\n")
    assert "Error: Must be even" in result.output
    assert "Got: 4" in result.output


def test_prompt_validator_usage_error(runner):
    @click.command()
    def cli():
        click.prompt(
            "Enter text",
            validator=lambda x: (_ for _ in ()).throw(click.UsageError("Invalid input format."))
        )

    result = runner.invoke(cli, input="test\n")
    assert "Error: Invalid input format." in result.output


def test_prompt_validator_transformation(runner):
    @click.command()
    def cli():
        val = click.prompt("Enter word", validator=lambda x: x.upper())
        click.echo(f"Got: {val}")

    result = runner.invoke(cli, input="hello\n")
    assert "Got: HELLO" in result.output


def test_prompt_validator_with_confirmation(runner):
    @click.command()
    def cli():
        val = click.prompt(
            "Enter number",
            type=int,
            confirmation_prompt=True,
            validator=lambda x: x * 10
        )
        click.echo(f"Got: {val}")

    result = runner.invoke(cli, input="5\n5\n")
    assert "Got: 50" in result.output
