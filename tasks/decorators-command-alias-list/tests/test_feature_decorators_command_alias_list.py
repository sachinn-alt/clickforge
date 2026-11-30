from __future__ import annotations
import click

def test_command_aliases_execution(runner):
    @click.group()
    def cli():
        pass

    @cli.command(aliases=["st", "stat"])
    def status():
        click.echo("STATUS RUN")

    result = runner.invoke(cli, ["status"])
    assert not result.exception
    assert result.exit_code == 0
    assert "STATUS RUN" in result.output

    result_alias1 = runner.invoke(cli, ["st"])
    assert not result_alias1.exception
    assert result_alias1.exit_code == 0
    assert "STATUS RUN" in result_alias1.output

    result_alias2 = runner.invoke(cli, ["stat"])
    assert not result_alias2.exception
    assert result_alias2.exit_code == 0
    assert "STATUS RUN" in result_alias2.output

def test_command_aliases_help_output(runner):
    @click.group()
    def cli():
        pass

    @cli.command(aliases=["alt"])
    def primary():
        """Primary help message."""
        click.echo("PRIMARY RUN")

    result = runner.invoke(cli, ["--help"])
    assert not result.exception
    assert result.exit_code == 0
    assert "primary" in result.output
    assert "alt" not in result.output
    assert "Primary help message." in result.output

def test_group_decorator_aliases(runner):
    @click.group()
    def cli():
        pass

    @cli.group(aliases=["sub-alias"])
    def subgroup():
        click.echo("SUBGROUP RUN")

    @subgroup.command()
    def inner():
        click.echo("INNER RUN")

    result = runner.invoke(cli, ["sub-alias", "inner"])
    assert not result.exception
    assert result.exit_code == 0
    assert "SUBGROUP RUN" in result.output
    assert "INNER RUN" in result.output
