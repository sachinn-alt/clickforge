import io
import pytest
import click
import click._termui_impl


def test_progressbar_custom_eta_formatter(runner, monkeypatch):
    monkeypatch.setattr(click._termui_impl, "isatty", lambda _: True)
    stream = io.StringIO()

    def custom_formatter(seconds):
        return f"CUSTOM:{int(seconds)}"

    with click.progressbar(
        range(5),
        label="test",
        eta_format_func=custom_formatter,
        file=stream,
    ) as bar:
        bar.avg = [2.0]
        bar.eta_known = True
        bar.render_progress()

    output = stream.getvalue()
    assert "CUSTOM:" in output


def test_progressbar_default_eta_formatter_when_none(runner, monkeypatch):
    monkeypatch.setattr(click._termui_impl, "isatty", lambda _: True)
    stream = io.StringIO()

    with click.progressbar(
        range(5),
        label="test",
        eta_format_func=None,
        file=stream,
    ) as bar:
        bar.avg = [2.0]
        bar.eta_known = True
        bar.render_progress()

    output = stream.getvalue()
    assert "00:00:" in output


def test_progressbar_eta_formatter_callable_called(runner):
    called_with = []

    def spy_formatter(seconds):
        called_with.append(seconds)
        return "SPY"

    bar = click._termui_impl.ProgressBar(range(3), eta_format_func=spy_formatter)
    bar.avg = [1.5]
    bar.eta_known = True
    res = bar.format_eta()
    assert res == "SPY"
    assert len(called_with) == 1
