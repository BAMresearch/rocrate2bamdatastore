"""The planner: the mesh.msh chain, the Snakefile spine, warnings, determinism."""

import pathlib
import typing

import pytest

from rocrate2openbis.crate import model, parser, reader
from rocrate2openbis.plan import naming, planner, render, spec

COLLECTION = "1_1"  # matches conftest.DEFAULT_COLLECTION; kept local so this file stays standalone


def object_by_code(plan: spec.UploadPlan, code: str) -> spec.ObjectSpec:
    """Fetch the single object with ``code`` from a plan (raises if absent)."""
    return next(o for o in plan.all_objects() if o.code == code)


def test_mesh_is_one_object_linking_the_chain(crate_plan: spec.UploadPlan) -> None:
    # The exact bug that killed the earlier uploader: mesh.msh must be ONE object that is
    # create_mesh's child AND run_simulation's parent.
    mesh = [o for o in crate_plan.all_objects() if o.code == "FILE_1_1_MESH_MSH"]
    assert len(mesh) == 1
    create_mesh = object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_2")
    run_simulation = object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_1")
    assert "FILE_1_1_MESH_MSH" in create_mesh.children
    assert "FILE_1_1_MESH_MSH" in run_simulation.parents


def test_snakefile_is_parent_of_both_scripts(crate_plan: spec.UploadPlan) -> None:
    snakefile = object_by_code(crate_plan, "FILE_1_1_SNAKEFILE")
    assert set(snakefile.children) == {"FILE_1_1_CREATE_MESH_PY", "FILE_1_1_RUN_SIMULATION_PY"}


def test_parameters_file_feeds_both_steps(crate_plan: spec.UploadPlan) -> None:
    # _EXTERNAL/parameters_1_1.json -> the full id is sanitized in, not just the basename (§13.2).
    params = "FILE_1_1_EXTERNAL_PARAMETERS_1_1_JSON"
    assert params in object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_2").parents
    assert params in object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_1").parents


def test_benchmark_step_has_no_links(crate_plan: spec.UploadPlan) -> None:
    # The benchmark CreateAction declares no object/result, so it is uploaded with no links.
    benchmark = object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_BENCHMARK")
    assert benchmark.children == ()
    assert benchmark.parents == ()


def test_step_dates_used_as_reported_with_no_bug_flagging(crate_plan: spec.UploadPlan) -> None:
    # The crate's real per-step timestamps are inverted by ~1-2ms (HANDOVER.md §4.2), but that is
    # far below openBIS's whole-second TIMESTAMP resolution, so start_date/end_date always come out
    # equal, never visibly inverted — there is nothing to warn about or annotate.
    assert crate_plan.warnings == []
    create_mesh = object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_2")
    assert create_mesh.properties["start_date"] == create_mesh.properties["end_date"]
    assert "upstream bug" not in create_mesh.properties.get("notes", "")


def test_plan_totals(crate_plan: spec.UploadPlan) -> None:
    objects = list(crate_plan.all_objects())
    assert len(crate_plan.collections) == 1
    assert len(objects) == 10
    assert sum(1 for o in objects if o.object_type == "ENTRY") == 7
    assert sum(1 for o in objects if o.object_type == "EXPERIMENTAL_STEP") == 3
    assert sum(1 for _ in crate_plan.datasets()) == 7


def test_plan_passes_integrity(crate_plan: spec.UploadPlan) -> None:
    crate_plan.check_integrity()  # must not raise


def test_all_objects_land_in_the_one_named_collection(crate_plan: spec.UploadPlan) -> None:
    codes = {c.code for c in crate_plan.collections}
    assert codes == {naming.collection_code(COLLECTION)}
    assert all(o.collection == naming.collection_code(COLLECTION) for o in crate_plan.all_objects())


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


def test_step_timestamps_localized_to_berlin(crate_plan: spec.UploadPlan) -> None:
    create_mesh = object_by_code(crate_plan, "STEP_1_1_PROCESSING_STEP_2")
    # openBIS TIMESTAMP format (no sub-second); the ~2 ms inverted gap collapses to equal seconds,
    # but the negative-duration warning still fires off the verbatim model timestamps.
    assert create_mesh.properties["start_date"] == "2026-06-30 18:59:12 +0200"
    assert create_mesh.properties["end_date"] == "2026-06-30 18:59:12 +0200"
    assert create_mesh.properties["finished_flag"] == "true"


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

    missing = [w for w in plan.warnings if w.kind == spec.MISSING_FILE]
    assert len(missing) == 1

    result = object_by_code(plan, "FILE_C_RESULT_JSON")
    assert result.dataset is None  # unhashable, unattachable — but the object still exists
    assert "MISSING" in result.properties["$document"]
    # The provenance link survives: the step still points at the (dataset-less) object.
    assert "FILE_C_RESULT_JSON" in object_by_code(plan, "STEP_C_PROCESSING_STEP_1").children
    plan.check_integrity()  # a missing file must not create a dangling link


def test_different_collections_never_share_codes(tmp_path: pathlib.Path) -> None:
    # Two crates uploaded into different collections must mint disjoint object codes — the
    # collision hazard §13.2 is guarding against (object codes are unique per space, not collection).
    root = tmp_path / "run"
    root.mkdir()
    (root / "script.py").write_text("print('hi')\n", encoding="utf-8")
    files = (model.FileEntity("script.py", "script.py", "text/x-python", ("File",)),)
    crate = model.Crate(profile=None, root=root, files=files, steps=(), main_entity=None)

    plan_a = planner.build_plan(crate, space="S", project="P", collection="A", crate_name="c")
    plan_b = planner.build_plan(crate, space="S", project="P", collection="B", crate_name="c")

    codes_a = {o.code for o in plan_a.all_objects()}
    codes_b = {o.code for o in plan_b.all_objects()}
    assert codes_a.isdisjoint(codes_b)


def test_repeated_rule_invocations_get_distinct_step_codes(tmp_path: pathlib.Path) -> None:
    # A workflow that sweeps several configs in one report invokes the same rule more than once
    # (reported live, 2026-09-29). Step codes are keyed off the CreateAction's @id, so each
    # invocation mints its own code; the readable per-invocation name lives in $name.
    root = tmp_path / "run"
    root.mkdir()
    steps = tuple(
        model.Step(
            id=f"#processing_step_{n}",
            name="GenerateMesh",
            raw_name=f"GenerateMesh_{n}",
            job_id=n,
            start_time="2026-06-30 18:59:12.000000",
            end_time="2026-06-30 18:59:13.000000",
            inputs=(),
            outputs=(f"mesh_{n}.msh",),  # non-empty so these are real steps, not synthetic wrappers
            tools=(),
        )
        for n in (4, 5)
    )
    crate = model.Crate(profile=None, root=root, files=(), steps=steps, main_entity=None)

    plan = planner.build_plan(crate, space="S", project="P", collection="C", crate_name="sweep")

    codes = {o.code for o in plan.all_objects()}
    assert codes == {"STEP_C_PROCESSING_STEP_4", "STEP_C_PROCESSING_STEP_5"}
    names = {o.name for o in plan.all_objects()}
    assert names == {"GenerateMesh_4", "GenerateMesh_5"}


def test_same_basename_different_directory_does_not_collide(tmp_path: pathlib.Path) -> None:
    # The bug this naming scheme exists to fix (reported live, 2026-09-28): a workflow that sweeps
    # several configs in one run commonly reuses a generic filename per config directory (e.g.
    # inputs/mesh_4/input.yaml, inputs/mesh_5/input.yaml). The full id is sanitized into the code
    # (§13.2), not just the basename, so these must mint distinct codes and both upload cleanly.
    root = tmp_path / "run"
    (root / "inputs" / "mesh_4").mkdir(parents=True)
    (root / "inputs" / "mesh_5").mkdir(parents=True)
    (root / "inputs" / "mesh_4" / "input.yaml").write_text("mesh: 4\n", encoding="utf-8")
    (root / "inputs" / "mesh_5" / "input.yaml").write_text("mesh: 5\n", encoding="utf-8")
    files = (
        model.FileEntity(
            "inputs/mesh_4/input.yaml", "inputs/mesh_4/input.yaml", "application/yaml", ("File",)
        ),
        model.FileEntity(
            "inputs/mesh_5/input.yaml", "inputs/mesh_5/input.yaml", "application/yaml", ("File",)
        ),
    )
    crate = model.Crate(profile=None, root=root, files=files, steps=(), main_entity=None)

    plan = planner.build_plan(crate, space="S", project="P", collection="C", crate_name="sweep")

    codes = {o.code for o in plan.all_objects()}
    assert codes == {"FILE_C_INPUTS_MESH_4_INPUT_YAML", "FILE_C_INPUTS_MESH_5_INPUT_YAML"}


def test_id_collision_after_sanitization_fails_loudly(tmp_path: pathlib.Path) -> None:
    # Two different ids that sanitize to the same code (a/b.json and a_b.json both -> A_B_JSON)
    # would still silently overwrite one another's dataset/links, so the planner must raise.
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
