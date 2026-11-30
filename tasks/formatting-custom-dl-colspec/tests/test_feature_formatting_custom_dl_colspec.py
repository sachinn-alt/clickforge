import pytest
import click


def test_write_dl_custom_col_width():
    formatter = click.HelpFormatter()
    formatter.write_dl(
        [("short", "Desc 1"), ("--very-long-option-key", "Desc 2")],
        col_width=15,
    )
    output = formatter.getvalue()
    lines = output.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("short")
    assert lines[1].startswith("--very-long-option-key")
    assert "Desc 2" in lines[2]


def test_write_dl_custom_col_width_wrapping():
    formatter = click.HelpFormatter()
    formatter.write_dl(
        [("extremelylongkey", "Description for item")],
        col_width=10,
    )
    output = formatter.getvalue()
    lines = output.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("extremelylongkey")
    assert "Description for item" in lines[1]


def test_write_dl_custom_col_width_multiple_rows():
    formatter = click.HelpFormatter()
    formatter.write_dl(
        [("a", "first"), ("b", "second")],
        col_width=20,
    )
    output = formatter.getvalue()
    lines = output.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("a")
    assert lines[1].startswith("b")


def test_write_dl_fallback_when_col_width_none():
    formatter = click.HelpFormatter()
    formatter.write_dl(
        [("a", "first")],
        col_width=None,
    )
    output = formatter.getvalue()
    assert "a" in output
    assert "first" in output
