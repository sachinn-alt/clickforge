import pytest
import click
from click.formatting import HelpFormatter

def test_write_dl_custom_separator():
    formatter = HelpFormatter()
    rows = [
        ("--foo", "The foo option"),
        ("-b", "The bar option"),
    ]
    formatter.write_dl(rows, separator=" = ")
    output = formatter.getvalue()
    lines = output.splitlines()
    assert lines[0].endswith("--foo = The foo option")
    assert lines[1].endswith("-b    = The bar option")

def test_write_dl_empty_separator():
    formatter = HelpFormatter()
    rows = [
        ("foo", "bar"),
    ]
    formatter.write_dl(rows, separator="")
    output = formatter.getvalue()
    assert "foo" in output
    assert "bar" in output

def test_write_dl_none_separator_defaults():
    formatter = HelpFormatter()
    rows = [
        ("foo", "bar"),
    ]
    formatter.write_dl(rows, separator=None)
    output = formatter.getvalue()
    assert "foo  bar" in output
