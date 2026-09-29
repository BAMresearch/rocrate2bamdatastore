"""Shared pytest fixtures. The whole suite is offline — no openBIS, no network."""

import pathlib
import zipfile

import pytest

from rocrate2openbis.crate import parser, reader
from rocrate2openbis.plan import planner, spec

FIXTURE_CRATE = pathlib.Path(__file__).resolve().parent / "test_data" / "fenics_rocrate.zip"
DEFAULT_COLLECTION = "1_1"
"""The collection name the shared fixtures build into — arbitrary, but matches the fixture's
original run key, so file/step codes read the same as they always have (IMPLEMENTATION_PLAN.md
§13.2 keys codes off the collection, not a run key)."""


@pytest.fixture(scope="session")
def crate_zip() -> pathlib.Path:
    """Path to the trimmed single-run RO-Crate test fixture (see tests/test_data/build_fixture.py)."""
    if not FIXTURE_CRATE.exists():
        pytest.skip(f"test fixture missing: {FIXTURE_CRATE} (run tests/test_data/build_fixture.py)")
    return FIXTURE_CRATE


@pytest.fixture(scope="session")
def crate_plan(crate_zip: pathlib.Path) -> spec.UploadPlan:
    """The upload plan built once from the fixture crate, into :data:`DEFAULT_COLLECTION`."""
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
        return planner.build_plan(
            crate,
            space="7.7_ARADERMA",
            project="P",
            collection=DEFAULT_COLLECTION,
            crate_name=crate_zip.name,
        )


@pytest.fixture
def crate_dir(crate_zip: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    """Extract the fixture crate into a directory — for tests that mutate a file on disk."""
    dest = tmp_path / "crate"
    with zipfile.ZipFile(crate_zip) as zf:
        zf.extractall(dest)
    return dest
