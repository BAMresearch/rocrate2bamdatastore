"""The planner: dedup/hoist, the mesh.msh chain, the Snakefile spine, warnings, determinism."""

import pathlib
import typing

import pytest

from rocrate2openbis.crate import model, parser, reader
from rocrate2openbis.plan import planner, render, spec


def object_by_code(plan: spec.UploadPlan, code: str) -> spec.ObjectSpec:
    """Fetch the single object with ``code`` from a plan (raises if absent)."""
    return next(o for o in plan.all_objects() if o.code == code)


def test_mesh_is_one_object_linking_the_chain(aggregate_plan: spec.UploadPlan) -> None:
    # The exact bug that killed the earlier uploader: mesh.msh must be ONE object that is
    # create_mesh's child AND run_simulation's parent.
    mesh = [o for o in aggregate_plan.all_objects() if o.code == "FILE_1_1_MESH_MSH"]
    assert len(mesh) == 1
    create_mesh = object_by_code(aggregate_plan, "STEP_1_1_CREATE_MESH")
    run_simulation = object_by_code(aggregate_plan, "STEP_1_1_RUN_SIMULATION")
    assert "FILE_1_1_MESH_MSH" in create_mesh.children
    assert "FILE_1_1_MESH_MSH" in run_simulation.parents


def test_shared_scripts_hoisted_to_workflow_once(aggregate_plan: spec.UploadPlan) -> None:
    codes = [o.code for o in aggregate_plan.all_objects()]
    for shared in ("FILE_WF_CREATE_MESH_PY", "FILE_WF_RUN_SIMULATION_PY", "FILE_WF_SNAKEFILE"):
        assert codes.count(shared) == 1
        assert object_by_code(aggregate_plan, shared).collection == "WORKFLOW"
    # ...and never duplicated per-run.
    assert not any(c.endswith("_CREATE_MESH_PY") and c != "FILE_WF_CREATE_MESH_PY" for c in codes)
    assert not any(c.endswith("_SNAKEFILE") and c != "FILE_WF_SNAKEFILE" for c in codes)


def test_per_run_payloads_stay_per_run(aggregate_plan: spec.UploadPlan) -> None:
    # mesh.msh differs per run, so there must be one per-run ENTRY, not a shared one.
    mesh_codes = [o.code for o in aggregate_plan.all_objects() if o.code.endswith("_MESH_MSH")]
    assert len(mesh_codes) == 12
    assert "FILE_WF_MESH_MSH" not in mesh_codes


def test_snakefile_is_parent_of_both_scripts(aggregate_plan: spec.UploadPlan) -> None:
    snakefile = object_by_code(aggregate_plan, "FILE_WF_SNAKEFILE")
    assert set(snakefile.children) == {"FILE_WF_CREATE_MESH_PY", "FILE_WF_RUN_SIMULATION_PY"}


def test_parameters_file_feeds_both_steps(aggregate_plan: spec.UploadPlan) -> None:
    params = "FILE_1_1_PARAMETERS_1_1_JSON"
    assert params in object_by_code(aggregate_plan, "STEP_1_1_CREATE_MESH").parents
    assert params in object_by_code(aggregate_plan, "STEP_1_1_RUN_SIMULATION").parents


def test_benchmark_step_has_no_links(aggregate_plan: spec.UploadPlan) -> None:
    # The benchmark CreateAction declares no object/result, so it is uploaded with no links.
    benchmark = object_by_code(aggregate_plan, "STEP_1_1_BENCHMARK")
    assert benchmark.children == ()
    assert benchmark.parents == ()


def test_exactly_24_negative_duration_warnings_none_synthetic(
    aggregate_plan: spec.UploadPlan,
) -> None:
    negatives = [w for w in aggregate_plan.warnings if w.kind == spec.NEGATIVE_DURATION]
    assert len(negatives) == 24  # 12 runs × 2 real steps
    assert all(
        w.object_code is not None and not w.object_code.endswith("_BENCHMARK") for w in negatives
    )


def test_plan_totals(aggregate_plan: spec.UploadPlan) -> None:
    objects = list(aggregate_plan.all_objects())
    assert len(aggregate_plan.collections) == 13  # WORKFLOW + 12 runs
    assert len(objects) == 87
    assert sum(1 for o in objects if o.object_type == "ENTRY") == 51
    assert sum(1 for o in objects if o.object_type == "EXPERIMENTAL_STEP") == 36
    assert sum(1 for _ in aggregate_plan.datasets()) == 51


def test_plan_passes_integrity(aggregate_plan: spec.UploadPlan) -> None:
    aggregate_plan.check_integrity()  # must not raise


def test_plan_is_deterministic(crate_zip: pathlib.Path) -> None:
    def build() -> str:
        with reader.open_crate(crate_zip) as raw:
            plan = planner.build_plan(
                parser.parse(raw), space="S", project="P", crate_name=crate_zip.name
            )
        return render.render_json(plan)

    assert build() == build()


def test_step_timestamps_localized_to_berlin(aggregate_plan: spec.UploadPlan) -> None:
    create_mesh = object_by_code(aggregate_plan, "STEP_1_1_CREATE_MESH")
    # openBIS TIMESTAMP format (no sub-second); the ~2 ms inverted gap collapses to equal seconds,
    # but the negative-duration warning still fires off the verbatim model timestamps.
    assert create_mesh.properties["start_date"] == "2026-06-30 18:59:12 +0200"
    assert create_mesh.properties["end_date"] == "2026-06-30 18:59:12 +0200"
    assert create_mesh.properties["finished_flag"] == "true"


def test_single_run_has_no_workflow_collection(single_run_dir: pathlib.Path) -> None:
    with reader.open_crate(single_run_dir) as raw:
        plan = planner.build_plan(parser.parse(raw), space="S", project="P", crate_name="single")
    codes = {c.code for c in plan.collections}
    assert "WORKFLOW" not in codes  # nothing is shared across runs when there is only one
    assert codes == {"RUN_SINGLE_RUN"}


def _minimal_crate_with_missing_file(tmp_path: pathlib.Path) -> model.Crate:
    """A one-run, two-file crate where one output file is absent from disk."""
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
    run = model.Run(
        key="r", root=root, files=(script, result), steps=(step,), main_entity="script.py"
    )
    return model.Crate(is_aggregate=False, profile=None, runs=(run,))


def test_missing_file_warns_creates_object_without_dataset(tmp_path: pathlib.Path) -> None:
    crate = _minimal_crate_with_missing_file(tmp_path)
    plan = planner.build_plan(crate, space="S", project="P", crate_name="minimal")

    missing = [w for w in plan.warnings if w.kind == spec.MISSING_FILE]
    assert len(missing) == 1

    result = object_by_code(plan, "FILE_R_RESULT_JSON")
    assert result.dataset is None  # unhashable, unattachable — but the object still exists
    assert "MISSING" in result.properties["$document"]
    # The provenance link survives: the step still points at the (dataset-less) object.
    assert "FILE_R_RESULT_JSON" in object_by_code(plan, "STEP_R_RUN").children
    plan.check_integrity()  # a missing file must not create a dangling link


def test_basename_collision_fails_loudly(tmp_path: pathlib.Path) -> None:
    # Two different-content files sharing a basename within one run would mint the same code.
    # Silently overwriting one would lose its dataset/links, so the planner must raise instead.
    root = tmp_path / "run"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    (root / "a" / "out.json").write_text('{"from": "a"}', encoding="utf-8")
    (root / "b" / "out.json").write_text('{"from": "b"}', encoding="utf-8")
    files = (
        model.FileEntity("a/out.json", "a/out.json", "application/json", ("File",)),
        model.FileEntity("b/out.json", "b/out.json", "application/json", ("File",)),
    )
    run = model.Run(key="r", root=root, files=files, steps=(), main_entity=None)
    crate = model.Crate(is_aggregate=False, profile=None, runs=(run,))

    with pytest.raises(spec.PlanError, match="collision"):
        planner.build_plan(crate, space="S", project="P", crate_name="collide")
