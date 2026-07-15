"""Phase 0 smoke tests: the package imports, the CLI parses, the fixture is a nested crate."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from rocrate2openbis import __version__
from rocrate2openbis.cli import build_parser, main


def test_version_is_nonempty_str() -> None:
    assert isinstance(__version__, str) and __version__


def test_parser_accepts_core_args() -> None:
    args = build_parser().parse_args(
        ["crate.zip", "--space", "7.7_ARADERMA", "--project", "P", "--dry-run"]
    )
    assert args.crate == "crate.zip"
    assert args.space == "7.7_ARADERMA"
    assert args.project == "P"
    assert args.dry_run is True
    assert args.on_missing_file == "ask"  # default


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["--help"])
    assert exc.value.code == 0


def test_main_scaffold_returns_nonzero() -> None:
    # Phase 0 scaffold: main() parses but the pipeline is not implemented yet.
    assert main(["crate.zip", "--space", "S", "--project", "P", "--dry-run"]) == 1


def test_fixture_is_a_nested_crate(crate_zip: Path) -> None:
    with zipfile.ZipFile(crate_zip) as zf:
        names = zf.namelist()
        assert "ro-crate-metadata.json" in names
        assert "Snakefile" in names
        subcrates = sorted(n for n in names if n.endswith(".zip"))
        assert len(subcrates) == 12  # one per run
        inner = zipfile.ZipFile(io.BytesIO(zf.read(subcrates[0])))
    inner_names = inner.namelist()
    assert "ro-crate-metadata.json" in inner_names
    assert "Snakefile" in inner_names
