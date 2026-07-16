"""``mapping.preflight`` — a datamodel mismatch must fail fast, before any upload."""

import typing

import pytest

from rocrate2openbis import mapping
from rocrate2openbis.backend.fake_backend import FakeBackend


def test_preflight_passes_with_the_target_datamodel() -> None:
    mapping.preflight(FakeBackend())  # default types match the mapping — must not raise


def test_preflight_fails_when_object_type_missing() -> None:
    backend = FakeBackend(object_types={"ENTRY": {"NAME"}})  # no EXPERIMENTAL_STEP
    with pytest.raises(mapping.PreflightError, match="EXPERIMENTAL_STEP"):
        mapping.preflight(backend)


def test_preflight_fails_when_step_property_unassigned() -> None:
    backend = FakeBackend(
        object_types={
            "ENTRY": {"NAME", "DOCUMENT"},
            "EXPERIMENTAL_STEP": {"NAME", "START_DATE"},  # missing END_DATE, FINISHED_FLAG
        }
    )
    with pytest.raises(mapping.PreflightError, match="end_date|finished_flag"):
        mapping.preflight(backend)


def test_preflight_tolerates_dollar_and_case_variation() -> None:
    # openBIS may report codes upper-cased and/or with a leading '$'; preflight normalises both.
    backend = FakeBackend(
        object_types={
            "ENTRY": set(),
            "EXPERIMENTAL_STEP": {"$START_DATE", "end_date", "FINISHED_FLAG", "$Name", "NOTES"},
        }
    )
    mapping.preflight(backend)  # must not raise
