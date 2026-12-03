from __future__ import annotations

import pytest
import click


def test_int_step_range_valid(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=2))
    def cli(val):
        click.echo(f"VAL:[{val}]")

    result = runner.invoke(cli, ["--val", "4"])
    assert result.exit_code == 0
    assert "VAL:[4]" in result.output


def test_int_step_range_invalid_step(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=3))
    def cli(val):
        click.echo(f"VAL:[{val}]")

    result = runner.invoke(cli, ["--val", "4"])
    assert result.exit_code != 0
    assert "is not a valid step multiple" in result.output


def test_int_step_range_out_of_bounds(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=10, step=2))
    def cli(val):
        click.echo(f"VAL:[{val}]")

    result = runner.invoke(cli, ["--val", "12"])
    assert result.exit_code != 0
    assert "is not in the range" in result.output


def test_int_step_range_invalid_constructor_zero():
    with pytest.raises(ValueError, match="Step must be greater than 0"):
        click.IntStepRange(min=0, max=10, step=0)


def test_int_step_range_invalid_constructor_negative():
    with pytest.raises(ValueError, match="Step must be greater than 0"):
        click.IntStepRange(min=0, max=10, step=-2)


def test_int_step_range_no_min_base(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(step=4))
    def cli(val):
        click.echo(f"VAL:[{val}]")

    result = runner.invoke(cli, ["--val", "5"])
    assert result.exit_code != 0
    assert "is not a valid step multiple of 4" in result.output

    result2 = runner.invoke(cli, ["--val", "8"])
    assert result2.exit_code == 0
    assert "VAL:[8]" in result2.output


def test_int_step_range_step_one_mutant_coverage(runner):
    @click.command()
    @click.option("--val", type=click.IntStepRange(min=0, max=5, step=1))
    def cli(val):
        click.echo(f"VAL:[{val}]")

    res0 = runner.invoke(cli, ["--val", "0"])
    assert res0.exit_code == 0
    assert "VAL:[0]" in res0.output

    res1 = runner.invoke(cli, ["--val", "1"])
    assert res1.exit_code == 0
    assert "VAL:[1]" in res1.output
