"""The reader: generic nested-crate detection, single-run path, and error handling."""

import pathlib
import typing

import pytest

from rocrate2openbis.crate import parser, reader


def test_aggregate_detected_with_twelve_runs(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        assert raw.is_aggregate is True
        assert len(raw.runs) == 12
        assert {r.key for r in raw.runs} == {
            "1_003125",
            "1_00625",
            "1_0125",
            "1_025",
            "1_05",
            "1_1",
            "2_003125",
            "2_00625",
            "2_0125",
            "2_025",
            "2_05",
            "2_1",
        }


def test_run_key_is_the_containing_directory_not_the_zip_stem(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        # The zips are named Fenics-1_1.zip; the run key is the folder "1_1", not the stem.
        assert "1_1" in {r.key for r in raw.runs}
        assert not any(r.key.startswith("Fenics") for r in raw.runs)


def test_single_run_directory_is_not_aggregate(single_run_dir: pathlib.Path) -> None:
    with reader.open_crate(single_run_dir) as raw:
        assert raw.is_aggregate is False
        assert len(raw.runs) == 1
        assert raw.runs[0].key == "single_run"


def test_missing_source_raises_crate_error(tmp_path: pathlib.Path) -> None:
    with pytest.raises(reader.CrateError):
        with reader.open_crate(tmp_path / "does_not_exist.zip"):
            pass


def test_reader_and_parser_source_are_generic() -> None:
    # The artifact-specific string must never leak into the parsing code (IMPLEMENTATION_PLAN.md §4).
    # Run-key *formats* may appear as docstring examples; the artifact name may not appear at all.
    for module in (reader, parser):
        source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
        assert "Fenics" not in source
