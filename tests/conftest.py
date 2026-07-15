"""Shared pytest fixtures. The whole suite is offline — no openBIS, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURE_CRATE = Path(__file__).resolve().parent / "test_data" / "fenics_rocrate.zip"


@pytest.fixture(scope="session")
def crate_zip() -> Path:
    """Path to the trimmed RO-Crate test fixture (see tests/test_data/build_fixture.py)."""
    if not FIXTURE_CRATE.exists():
        pytest.skip(f"test fixture missing: {FIXTURE_CRATE} (run tests/test_data/build_fixture.py)")
    return FIXTURE_CRATE
