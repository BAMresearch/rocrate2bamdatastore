"""The planner: the mesh chain, the Snakefile spine, code minting, determinism.

Runs against the fixture generated from ``example/snakemake_wf`` (``build_fixtures.py``). That
workflow is a five-config sweep, so it exercises the repeated-rule and shared-basename cases that
§13.6 was written for.
"""

import pathlib
import typing

import pytest

from rocrate2openbis.crate import model, parser, reader
from rocrate2openbis.plan import naming, planner, render, spec

COLLECTION = "1_1"  # matches conftest.DEFAULT_COLLECTION; kept local so this file reads standalone

# The mesh_1 branch, by object code. GenerateMesh_4 writes mesh.msh, RunSimulation_3 consumes it.
MESH = "FILE_1_1_RESULTS_MESH_1_MESH_MSH"
GENERATE = "STEP_1_1_ACTION_4"
SIMULATE = "STEP_1_1_ACTION_3"


def object_by_code(plan: spec.UploadPlan, code: str) -> spec.ObjectSpec:
    """Fetch the single object with ``code`` from a plan (raises if absent)."""
    return next(o for o in plan.all_objects() if o.code == code)


def test_mesh_is_one_object_linking_the_chain(crate_plan: spec.UploadPlan) -> None:
    # The exact bug that killed the earlier uploader (HANDOVER §5): the mesh must be ONE object
    # that is GenerateMesh's child AND RunSimulation's parent.
    assert len([o for o in crate_plan.all_objects() if o.code == MESH]) == 1
    assert MESH in object_by_code(crate_plan, GENERATE).children
    assert MESH in object_by_code(crate_plan, SIMULATE).parents
    # ...and the edge is authored on the step side only.
    mesh = object_by_code(crate_plan, MESH)
    assert mesh.parents == () and mesh.children == ()


def test_snakefile_is_parent_of_every_script(crate_plan: spec.UploadPlan) -> None:
    snakefile = object_by_code(crate_plan, "FILE_1_1_SNAKEFILE")
    assert set(snakefile.children) == {
        "FILE_1_1_SCRIPTS_CONVERGENCE_PLOT_PY",
        "FILE_1_1_SCRIPTS_MESHING_PY",
        "FILE_1_1_SCRIPTS_POSTPROCESSING_PY",
        "FILE_1_1_SCRIPTS_SIMULATION_PY",
    }


def test_each_config_gets_its_own_input_entry(crate_plan: spec.UploadPlan) -> None:
    # Five files all named input.yaml, differing only by directory — §13.6's collision case.
    codes = {o.code for o in crate_plan.all_objects() if o.code.endswith("_INPUT_YAML")}
    assert codes == {f"FILE_1_1_INPUTS_MESH_{n}_INPUT_YAML" for n in range(1, 6)}


def test_repeated_rule_invocations_get_distinct_codes(crate_plan: spec.UploadPlan) -> None:
    # GenerateMesh runs five times in this one report; each invocation needs its own object.
    steps = [o for o in crate_plan.all_objects() if o.kind == spec.STEP_KIND]
    generate = [o for o in steps if o.name.startswith("GenerateMesh")]
    assert len(generate) == 5
    assert len({o.code for o in generate}) == 5
    # The readable per-invocation name lives in $name, not the code (§13.6).
    assert {o.name for o in generate} == {f"GenerateMesh_{n}" for n in (4, 7, 10, 13, 16)}


def test_plan_totals(crate_plan: spec.UploadPlan) -> None:
    objects = list(crate_plan.all_objects())
    assert len(crate_plan.collections) == 1
    assert len(objects) == 54
    assert sum(1 for o in objects if o.object_type == "ENTRY") == 37
    assert sum(1 for o in objects if o.object_type == "EXPERIMENTAL_STEP") == 17
    assert sum(1 for _ in crate_plan.datasets()) == 37


def test_plan_passes_integrity(crate_plan: spec.UploadPlan) -> None:
    crate_plan.check_integrity()  # must not raise


def test_no_file_is_wrongly_reported_missing(crate_plan: spec.UploadPlan) -> None:
    # Everything this crate declares is inside it, so a MISSING_FILE warning would be a defect.
    assert [w for w in crate_plan.warnings if w.kind == spec.MISSING_FILE] == []


def test_all_objects_land_in_the_one_named_collection(crate_plan: spec.UploadPlan) -> None:
    expected = naming.collection_code(COLLECTION)
    assert {c.code for c in crate_plan.collections} == {expected}
    assert all(o.collection == expected for o in crate_plan.all_objects())


def test_plan_is_deterministic(crate_zip: pathlib.Path) -> None:
    def build() -> str:
        with reader.open_crate(crate_zip) as raw:
            plan = planner.build_plan(
                parser.parse(raw),
                space="S",
                project="P",
                collection=COLLECTION,
                crate_name=crate_zip.name,
            )
        return render.render_json(plan)

    assert build() == build()


@pytest.mark.xfail(
    reason="IMPLEMENTATION_PLAN.md §14.2 defect 1: snakemake-report-plugin-rocrate emits ISO-8601 "
    "with an offset, which util/timestamps.localize_berlin cannot parse, so the raw string passes "
    "through and openBIS would reject it. Fixed in Phase 6 — these values already carry a "
    "timezone and must be converted, not reinterpreted as Europe/Berlin.",
    strict=True,
)
def test_step_timestamps_reach_openbis_format(crate_plan: spec.UploadPlan) -> None:
    import re

    openbis_ts = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}$")
    steps = [o for o in crate_plan.all_objects() if o.kind == spec.STEP_KIND]
    assert steps
    assert all(openbis_ts.match(o.properties["start_date"]) for o in steps)


def test_step_properties_are_present_even_though_dates_are_not_yet_valid(
    crate_plan: spec.UploadPlan,
) -> None:
    # Guards the rest of the step mapping while the timestamp defect above is outstanding, so a
    # regression elsewhere is not masked by the xfail.
    step = object_by_code(crate_plan, GENERATE)
    assert step.properties["$name"] == "GenerateMesh_4"
    assert step.properties["finished_flag"] == "true"
    assert "start_date" in step.properties and "end_date" in step.properties


def _minimal_crate_with_missing_file(tmp_path: pathlib.Path) -> model.Crate:
    """A two-file crate where one output file is absent from disk."""
    root = tmp_path / "run"
    root.mkdir()
    (root / "script.py").write_text("print('hi')\n", encoding="utf-8")  # present
    # result.json is declared but deliberately not written to disk.
    script = model.FileEntity("script.py", "script.py", "text/x-python", ("File",))
    result = model.FileEntity("result.json", "result.json", "application/json", ("File",))
    step = model.Step(
        id="#processing_step_1",
        name="run",
        raw_name="run_1",
        job_id=1,
        start_time="2026-06-30 18:59:12.000000",
        end_time="2026-06-30 18:59:13.000000",
        inputs=("script.py",),
        outputs=("result.json",),
        tools=(),
    )
    return model.Crate(
        profile=None, root=root, files=(script, result), steps=(step,), main_entity="script.py"
    )


def test_missing_file_warns_creates_object_without_dataset(tmp_path: pathlib.Path) -> None:
    crate = _minimal_crate_with_missing_file(tmp_path)
    plan = planner.build_plan(crate, space="S", project="P", collection="C", crate_name="minimal")

    assert len([w for w in plan.warnings if w.kind == spec.MISSING_FILE]) == 1

    result = object_by_code(plan, "FILE_C_RESULT_JSON")
    assert result.dataset is None  # unhashable, unattachable — but the object still exists
    assert "MISSING" in result.properties["$document"]
    # The provenance link survives: the step still points at the (dataset-less) object.
    assert "FILE_C_RESULT_JSON" in object_by_code(plan, "STEP_C_PROCESSING_STEP_1").children
    plan.check_integrity()  # a missing file must not create a dangling link


def test_different_collections_never_share_codes(tmp_path: pathlib.Path) -> None:
    # Codes are unique per openBIS *space*, not per collection, so two crates uploaded into two
    # collections must mint disjoint codes (§13.2).
    root = tmp_path / "run"
    root.mkdir()
    (root / "script.py").write_text("print('hi')\n", encoding="utf-8")
    files = (model.FileEntity("script.py", "script.py", "text/x-python", ("File",)),)
    crate = model.Crate(profile=None, root=root, files=files, steps=(), main_entity=None)

    plan_a = planner.build_plan(crate, space="S", project="P", collection="A", crate_name="c")
    plan_b = planner.build_plan(crate, space="S", project="P", collection="B", crate_name="c")

    assert {o.code for o in plan_a.all_objects()}.isdisjoint({o.code for o in plan_b.all_objects()})


def test_id_collision_after_sanitization_fails_loudly(tmp_path: pathlib.Path) -> None:
    # Two different ids that sanitize to the same code (a/b.json and a_b.json both -> A_B_JSON)
    # would silently overwrite one another's dataset/links, so the planner must raise.
    root = tmp_path / "run"
    (root / "a").mkdir(parents=True)
    (root / "a" / "b.json").write_text('{"from": "a/b"}', encoding="utf-8")
    (root / "a_b.json").write_text('{"from": "a_b"}', encoding="utf-8")
    files = (
        model.FileEntity("a/b.json", "a/b.json", "application/json", ("File",)),
        model.FileEntity("a_b.json", "a_b.json", "application/json", ("File",)),
    )
    crate = model.Crate(profile=None, root=root, files=files, steps=(), main_entity=None)

    with pytest.raises(spec.PlanError, match="collision"):
        planner.build_plan(crate, space="S", project="P", collection="C", crate_name="collide")
