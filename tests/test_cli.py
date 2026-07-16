"""The CLI: --dry-run prints a plan and exits 0; --json is valid; the write side is deferred."""

import json
import pathlib
import typing

from rocrate2openbis.cli import main


def test_dry_run_exits_zero_and_prints_plan(crate_zip: pathlib.Path, capsys: typing.Any) -> None:
    code = main([str(crate_zip), "--space", "7.7_ARADERMA", "--project", "P", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "COLLECTION /7.7_ARADERMA/P/WORKFLOW" in out
    assert "provenance-run-crate" in out


def test_dry_run_json_is_valid_and_complete(crate_zip: pathlib.Path, capsys: typing.Any) -> None:
    code = main([str(crate_zip), "--space", "S", "--project", "P", "--dry-run", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["objects"] == 87
    assert payload["summary"]["datasets"] == 51
    assert payload["warnings"]["counts"]["negative_duration"] == 24


def test_write_side_not_implemented_returns_one(
    crate_zip: pathlib.Path, capsys: typing.Any
) -> None:
    code = main([str(crate_zip), "--space", "S", "--project", "P"])  # no --dry-run
    assert code == 1
    assert "Phase 2" in capsys.readouterr().err


def test_bad_crate_returns_two(tmp_path: pathlib.Path, capsys: typing.Any) -> None:
    code = main([str(tmp_path / "nope.zip"), "--space", "S", "--project", "P", "--dry-run"])
    assert code == 2
    assert "error:" in capsys.readouterr().err
