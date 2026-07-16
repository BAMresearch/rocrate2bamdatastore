"""``UploadPlan.check_integrity`` — the guard that makes broken links unshippable."""

import typing

import pytest

from rocrate2openbis.plan import spec


def _plan_with(objects: list[spec.ObjectSpec]) -> spec.UploadPlan:
    return spec.UploadPlan(
        space="S",
        project="P",
        crate_name="c",
        is_aggregate=False,
        profile=None,
        n_runs=1,
        collections=[
            spec.CollectionSpec(code="RUN_X", collection_type="COLLECTION", objects=objects)
        ],
    )


def _obj(code: str, **kwargs: typing.Any) -> spec.ObjectSpec:
    return spec.ObjectSpec(
        code=code, object_type="ENTRY", collection="RUN_X", name=code, kind=spec.FILE_KIND, **kwargs
    )


def test_valid_plan_passes() -> None:
    plan = _plan_with([_obj("A"), _obj("B", parents=("A",))])
    plan.check_integrity()  # must not raise


def test_dangling_link_raises() -> None:
    plan = _plan_with([_obj("A", children=("GHOST",))])
    with pytest.raises(spec.PlanError, match="dangling"):
        plan.check_integrity()


def test_duplicate_code_raises() -> None:
    plan = _plan_with([_obj("A"), _obj("A")])
    with pytest.raises(spec.PlanError, match="duplicate"):
        plan.check_integrity()
