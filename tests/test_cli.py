"""The CLI: --dry-run prints a plan; the upload path runs preflight + executor through a backend."""

import json
import pathlib
import typing

import pytest

from rocrate2openbis import cli
from rocrate2openbis.backend.fake_backend import FakeBackend
from rocrate2openbis.cli import main
from rocrate2openbis.plan import spec


def _missing(message: str = "mesh.msh (run r) is declared but absent") -> list[spec.PlanWarning]:
    return [spec.PlanWarning(kind=spec.MISSING_FILE, message=message)]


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


def test_bad_crate_returns_two(tmp_path: pathlib.Path, capsys: typing.Any) -> None:
    code = main([str(tmp_path / "nope.zip"), "--space", "S", "--project", "P", "--dry-run"])
    assert code == 2
    assert "error:" in capsys.readouterr().err


def test_space_and_project_are_upper_cased(crate_zip: pathlib.Path, capsys: typing.Any) -> None:
    # openBIS canonicalises codes to upper case; a lower-case project must not reach the identifiers.
    code = main([str(crate_zip), "--space", "7.7_araderma", "--project", "throwaway", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "/7.7_ARADERMA/THROWAWAY/WORKFLOW" in out
    assert "throwaway" not in out


def test_upload_path_runs_executor_through_backend(
    crate_zip: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: typing.Any
) -> None:
    # Inject a fake backend so the upload path runs end-to-end with no network or prompt.
    fake = FakeBackend()
    monkeypatch.setattr(cli, "_make_backend", lambda args: fake)

    code = main([str(crate_zip), "--space", "7.7_ARADERMA", "--project", "P"])  # no --dry-run

    assert code == 0
    # The whole plan was written through the backend.
    assert len(fake.objects) == 87
    assert fake.object_exists("7.7_ARADERMA", "P", "FILE_WF_SNAKEFILE")
    assert "created 87 objects" in capsys.readouterr().err


def test_upload_preflight_failure_returns_two(
    crate_zip: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: typing.Any
) -> None:
    # A datamodel missing EXPERIMENTAL_STEP must abort before anything is written.
    bad = FakeBackend(object_types={"ENTRY": {"NAME"}})
    monkeypatch.setattr(cli, "_make_backend", lambda args: bad)

    code = main([str(crate_zip), "--space", "S", "--project", "P"])

    assert code == 2
    assert "preflight failed" in capsys.readouterr().err
    assert not bad.objects  # nothing written


def test_upload_backend_login_failure_returns_two_cleanly(
    crate_zip: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: typing.Any
) -> None:
    def _boom(args: typing.Any) -> FakeBackend:
        raise ConnectionError("no route to host")

    monkeypatch.setattr(cli, "_make_backend", _boom)
    code = main([str(crate_zip), "--space", "S", "--project", "P"])
    assert code == 2
    assert "could not connect" in capsys.readouterr().err  # a clean message, not a traceback


@pytest.mark.parametrize(
    ("policy", "answer", "expected"),
    [("fail", None, False), ("skip", None, True), ("ask", "y", True), ("ask", "", False)],
)
def test_resolve_missing_files_policy(
    monkeypatch: pytest.MonkeyPatch, policy: str, answer: str | None, expected: bool
) -> None:
    if answer is not None:
        monkeypatch.setattr("builtins.input", lambda *a: answer)
    assert cli._resolve_missing_files(_missing(), policy) is expected


def test_upload_skip_missing_file_creates_object_without_dataset(
    single_run_dir: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (single_run_dir / "mesh.msh").unlink()  # declared in the crate, now absent from disk
    fake = FakeBackend()
    monkeypatch.setattr(cli, "_make_backend", lambda args: fake)

    code = main(
        [str(single_run_dir), "--space", "S", "--project", "P", "--on-missing-file", "skip"]
    )

    assert code == 0
    mesh = fake.object("S", "FILE_SINGLE_RUN_MESH_MSH")
    assert mesh.dataset_types == set()  # object created, but no dataset for the absent file


def test_upload_fail_missing_file_aborts_before_backend(
    single_run_dir: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (single_run_dir / "mesh.msh").unlink()

    def _must_not_run(args: typing.Any) -> FakeBackend:
        raise AssertionError("backend must not be constructed when aborting on a missing file")

    monkeypatch.setattr(cli, "_make_backend", _must_not_run)
    code = main(
        [str(single_run_dir), "--space", "S", "--project", "P", "--on-missing-file", "fail"]
    )
    assert code == 2
