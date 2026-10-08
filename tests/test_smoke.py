"""Smoke tests: the package imports, the CLI parses, the fixture is a readable crate."""

import io
import pathlib
import typing
import zipfile

import pytest

from rocrate2openbis import __version__
from rocrate2openbis.cli import build_parser


def test_version_is_nonempty_str() -> None:
    assert isinstance(__version__, str) and __version__


def test_parser_accepts_core_args() -> None:
    args = build_parser().parse_args(
        ["crate.zip", "--space", "7.7_ARADERMA", "--project", "P", "--collection", "C", "--dry-run"]
    )
    assert args.crate == "crate.zip"
    assert args.space == "7.7_ARADERMA"
    assert args.project == "P"
    assert args.collection == "C"
    assert args.dry_run is True
    assert args.on_missing_file == "ask"  # default


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["--help"])
    assert exc.value.code == 0


def test_collection_is_required() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["crate.zip", "--space", "S", "--project", "P"])
    assert exc.value.code == 2


def test_fixture_is_a_flat_crate(crate_zip: pathlib.Path) -> None:
    with zipfile.ZipFile(crate_zip) as zf:
        names = zf.namelist()
        assert "ro-crate-metadata.json" in names
        assert "Snakefile" in names
        # A nested .zip payload must not itself be a crate — the reader handles exactly one run
        # (§13.1), so a nested crate would be silently ignored rather than unpacked.
        for name in names:
            if name.endswith(".zip"):
                inner = zipfile.ZipFile(io.BytesIO(zf.read(name)))
                assert "ro-crate-metadata.json" not in inner.namelist()
