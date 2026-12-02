from __future__ import annotations

import pytest

import click


def test_int_step_range_valid(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=2))
    def cli(val):
        click.echo(f"VAL:{val}")

    result = runner.invoke(cli, ["--val", "4"])
    assert result.exit_code == 0
    assert result.output.strip() == "VAL:4"

    result = runner.invoke(cli, ["--val", "0"])
    assert result.exit_code == 0
    assert result.output.strip() == "VAL:0"


def test_int_step_range_invalid_step(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=3))
    def cli(val):
        click.echo(f"VAL:{val}")

    result = runner.invoke(cli, ["--val", "4"])
    assert result.exit_code == 2
    assert "not a valid step multiple" in result.output


def test_int_step_range_out_of_bounds(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=2))
    def cli(val):
        click.echo(f"VAL:{val}")

    result = runner.invoke(cli, ["--val", "12"])
    assert result.exit_code == 2
    assert "is not in the range" in result.output


def test_int_step_range_invalid_step_parameter():
    with pytest.raises(ValueError, match="Step must be greater than zero."):
        click.IntStepRange(min=0, max=10, step=0)

    with pytest.raises(ValueError, match="Step must be greater than zero."):
        click.IntStepRange(min=0, max=10, step=-2)


def test_int_step_range_info_dict():
    t = click.IntStepRange(min=1, max=10, step=3)
    info = t.to_info_dict()
    assert info["step"] == 3
    assert info["min"] == 1
    assert info["max"] == 10
