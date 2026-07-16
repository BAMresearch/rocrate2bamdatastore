"""Shared pytest fixtures. The whole suite is offline — no openBIS, no network."""

import io
import pathlib
import typing
import zipfile

import pytest

from rocrate2openbis.crate import parser, reader
from rocrate2openbis.plan import planner, spec

FIXTURE_CRATE = pathlib.Path(__file__).resolve().parent / "test_data" / "fenics_rocrate.zip"


@pytest.fixture(scope="session")
def crate_zip() -> pathlib.Path:
    """Path to the trimmed RO-Crate test fixture (see tests/test_data/build_fixture.py)."""
    if not FIXTURE_CRATE.exists():
        pytest.skip(f"test fixture missing: {FIXTURE_CRATE} (run tests/test_data/build_fixture.py)")
    return FIXTURE_CRATE


@pytest.fixture(scope="session")
def aggregate_plan(crate_zip: pathlib.Path) -> spec.UploadPlan:
    """The upload plan built once from the aggregate fixture (built inside the crate's temp dir)."""
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
        return planner.build_plan(
            crate, space="7.7_ARADERMA", project="P", crate_name=crate_zip.name
        )


@pytest.fixture
def single_run_dir(crate_zip: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    """Extract one per-run subcrate into a directory — the single-run (non-aggregate) fixture."""
    with zipfile.ZipFile(crate_zip) as zf:
        subcrate = sorted(n for n in zf.namelist() if n.endswith(".zip"))[0]
        data = zf.read(subcrate)
    dest = tmp_path / "single_run"
    with zipfile.ZipFile(io.BytesIO(data)) as inner:
        inner.extractall(dest)
    return dest
