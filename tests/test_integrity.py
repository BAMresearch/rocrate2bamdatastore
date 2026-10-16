"""``UploadPlan.check_integrity`` — the guard that makes broken links unshippable."""

import typing

import pytest

from rocrate2openbis.plan import spec


def _plan_with(objects: list[spec.ObjectSpec]) -> spec.UploadPlan:
    return spec.UploadPlan(
        space="S",
        project="P",
        crate_name="c",
        profile=None,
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


def test_self_loop_raises() -> None:
    plan = _plan_with([_obj("A", children=("A",))])
    with pytest.raises(spec.PlanError, match="cycle"):
        plan.check_integrity()


def test_object_as_both_parent_and_child_raises() -> None:
    # The shape that motivated the check: a Nextflow `publish` step carried the same file as both
    # its input and its output (IMPLEMENTATION_PLAN.md §17.1 defect 3). A two-node cycle.
    plan = _plan_with([_obj("FILE"), _obj("STEP", parents=("FILE",), children=("FILE",))])
    with pytest.raises(spec.PlanError, match="cycle"):
        plan.check_integrity()


def test_longer_cycle_raises() -> None:
    # A → B → C → A, authored entirely through `children`.
    plan = _plan_with(
        [
            _obj("A", children=("B",)),
            _obj("B", children=("C",)),
            _obj("C", children=("A",)),
        ]
    )
    with pytest.raises(spec.PlanError, match="cycle"):
        plan.check_integrity()


def test_cycle_spanning_both_link_directions_raises() -> None:
    # Links are authored on one side only (§7), so a cycle can be split across a `children` edge
    # and a `parents` edge. The check reads both directions into one graph.
    plan = _plan_with([_obj("A", children=("B",)), _obj("B"), _obj("A2", parents=("B",))])
    plan.check_integrity()  # A → B → A2 is a chain, not a cycle

    plan = _plan_with([_obj("A", children=("B",)), _obj("B"), _obj("A_", parents=("B",))])
    plan.collections[0].objects[0].parents = ("A_",)  # closes A_ → A → B → A_
    with pytest.raises(spec.PlanError, match="cycle"):
        plan.check_integrity()


def test_diamond_is_not_a_cycle() -> None:
    # Two paths reaching the same node is normal provenance (a file consumed by two steps), and
    # must not be mistaken for a cycle — the check tracks the active path, not merely "seen".
    plan = _plan_with(
        [
            _obj("ROOT", children=("LEFT", "RIGHT")),
            _obj("LEFT", children=("SINK",)),
            _obj("RIGHT", children=("SINK",)),
            _obj("SINK"),
        ]
    )
    plan.check_integrity()  # must not raise


def test_cycle_message_names_the_loop() -> None:
    plan = _plan_with([_obj("A", children=("B",)), _obj("B", children=("A",))])
    with pytest.raises(spec.PlanError) as exc:
        plan.check_integrity()
    assert "A" in str(exc.value) and "B" in str(exc.value)
