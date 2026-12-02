"""Specification of the M0 command line stub."""

import pytest

from focus_tracker import __version__
from focus_tracker.cli import NOT_IMPLEMENTED_EXIT, SUBCOMMANDS, main


def test_version_flag_prints_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_unknown_subcommand_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["frobnicate"])
    assert exc.value.code != 0


def test_missing_subcommand_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code != 0


@pytest.mark.parametrize("name", SUBCOMMANDS)
def test_stub_subcommands_exit_2(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([name]) == NOT_IMPLEMENTED_EXIT == 2
    assert "not implemented" in capsys.readouterr().err
