from __future__ import annotations
import pytest
import click

def test_cleanup_priority_execution(runner):
    order = []
    @click.command()
    @click.pass_context
    def cli(ctx):
        ctx.register_cleanup(lambda: order.append("low"), priority=0)
        ctx.register_cleanup(lambda: order.append("high"), priority=10)
        ctx.register_cleanup(lambda: order.append("medium"), priority=5)

    result = runner.invoke(cli)
    assert not result.exception
    assert order == ["high", "medium", "low"]

def test_cleanup_lifo_for_equal_priority(runner):
    order = []
    @click.command()
    @click.pass_context
    def cli(ctx):
        ctx.register_cleanup(lambda: order.append("first"), priority=1)
        ctx.register_cleanup(lambda: order.append("second"), priority=1)

    result = runner.invoke(cli)
    assert not result.exception
    assert order == ["second", "first"]

def test_cleanup_exception_isolation(runner):
    executed = []
    @click.command()
    @click.pass_context
    def cli(ctx):
        ctx.register_cleanup(lambda: executed.append("after"), priority=0)
        ctx.register_cleanup(lambda: (executed.append("faulty"), 1/0)[1], priority=10)

    result = runner.invoke(cli)
    assert result.exit_code != 0
    assert "faulty" in executed
    assert "after" in executed

def test_cleanup_return_value_preservation(runner):
    @click.command()
    @click.pass_context
    def cli(ctx):
        res = ctx.register_cleanup(lambda: None, priority=42)
        assert callable(res)

    result = runner.invoke(cli)
    assert not result.exception
