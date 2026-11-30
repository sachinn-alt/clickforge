from __future__ import annotations

import pytest
import click

def test_register_cleanup_basic():
    order = []
    @click.command()
    @click.pass_context
    def cli(ctx):
        ctx.register_cleanup(lambda: order.append("first"))
        ctx.register_cleanup(lambda: order.append("second"))

    result = click.testing.CliRunner().invoke(cli, [])
    assert result.exit_code == 0
    assert order == ["second", "first"]

def test_register_cleanup_reverse_order():
    executed = []
    ctx = click.Context(click.Command("test"))
    with ctx:
        ctx.register_cleanup(lambda: executed.append(1))
        ctx.register_cleanup(lambda: executed.append(2))
        ctx.register_cleanup(lambda: executed.append(3))
    assert executed == [3, 2, 1]

def test_register_cleanup_exception_isolation():
    executed = []
    ctx = click.Context(click.Command("test"))
    with ctx:
        ctx.register_cleanup(lambda: executed.append("c1"))
        ctx.register_cleanup(lambda: (_ for _ in ()).throw(ValueError("fail")))
        ctx.register_cleanup(lambda: executed.append("c3"))
    
    assert "c3" in executed
    assert "c1" in executed
