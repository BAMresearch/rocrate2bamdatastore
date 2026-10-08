"""The executor: idempotent get-or-create, dataset attach, linking, resume, continue-on-error."""

import pathlib
import typing

import pytest

from rocrate2openbis import executor
from rocrate2openbis.backend.fake_backend import FakeBackend
from rocrate2openbis.plan import planner, spec

SPACE = "7.7_ARADERMA"  # matches conftest.crate_plan


def test_execute_writes_the_whole_plan(crate_plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    result = executor.execute(crate_plan, backend)

    assert result.ok
    assert result.created_objects == 54
    assert result.created_collections == 1
    assert result.attached_datasets == 37
    assert len(backend.objects) == 54


def test_execute_is_idempotent(crate_plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(crate_plan, backend)
    second = executor.execute(crate_plan, backend)

    # The exact bug we guard against: a re-run must create nothing.
    assert second.created_objects == 0
    assert second.created_collections == 0
    assert second.attached_datasets == 0
    assert second.skipped_objects == 54
    assert second.skipped_datasets == 37
    assert len(backend.objects) == 54  # no duplicates
    # Links are re-applied every run (same end state, no reads to diff against) — a resume is a
    # no-op for objects/datasets but still re-sets each edge. 18 objects carry links: the 17 steps
    # plus the Snakefile, which owns the spine to its scripts (§6).
    assert second.linked_objects == 18


def test_execute_links_the_mesh_chain_one_side_each(crate_plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(crate_plan, backend)

    create_mesh = backend.object(SPACE, "STEP_1_1_ACTION_4")
    run_simulation = backend.object(SPACE, "STEP_1_1_ACTION_3")
    mesh = backend.object(SPACE, "FILE_1_1_RESULTS_MESH_1_MESH_MSH")

    # mesh.msh is create_mesh's child and run_simulation's parent — one object, chain linked.
    assert "FILE_1_1_RESULTS_MESH_1_MESH_MSH" in create_mesh.children
    assert "FILE_1_1_RESULTS_MESH_1_MESH_MSH" in run_simulation.parents
    # ...and the edge is authored on one side only: the ENTRY itself carries no links.
    assert mesh.parents == ()
    assert mesh.children == ()


def test_execute_writes_the_run_wrapper_step(crate_plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(crate_plan, backend)

    # This plugin's run wrapper declares the run's overall inputs and outputs, so unlike the old
    # `benchmark` wrapper it is NOT synthetic and is written WITH links that duplicate the real
    # steps' edges. Pinned as current behaviour; IMPLEMENTATION_PLAN.md §14.2 keeps the policy open.
    wrapper = backend.object(SPACE, "STEP_1_1_ACTION_WORKFLOW_RUN")
    assert wrapper.parents != () or wrapper.children != ()


def test_session_refreshed_before_linking(crate_plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(crate_plan, backend)
    # One collection → no refresh between collections, plus the one refresh before linking.
    assert backend.session_refreshes == 1


def test_missing_file_object_created_without_dataset(tmp_path: pathlib.Path) -> None:
    from rocrate2openbis.crate import model

    root = tmp_path / "run"
    root.mkdir()
    (root / "script.py").write_text("print('hi')\n", encoding="utf-8")
    files = (
        model.FileEntity("script.py", "script.py", "text/x-python", ("File",)),
        model.FileEntity("result.json", "result.json", "application/json", ("File",)),  # absent
    )
    step = model.Step(
        id="#s1",
        name="run",
        raw_name="run_1",
        job_id=1,
        start_time="2026-06-30 18:59:12.000000",
        end_time="2026-06-30 18:59:13.000000",
        inputs=("script.py",),
        outputs=("result.json",),
        tools=(),
    )
    crate = model.Crate(
        profile=None, root=root, files=files, steps=(step,), main_entity="script.py"
    )
    the_plan = planner.build_plan(crate, space=SPACE, project="P", collection="C", crate_name="c")

    backend = FakeBackend()
    result = executor.execute(the_plan, backend)

    assert result.ok
    missing_obj = backend.object(SPACE, "FILE_C_RESULT_JSON")
    assert missing_obj.dataset_types == set()  # no dataset attached for the absent file
    # ...but the provenance link to it survives.
    assert "FILE_C_RESULT_JSON" in backend.object(SPACE, "STEP_C_S1").children


class _FailOnCode(FakeBackend):
    """A backend that raises when a specific object code is created (to test error handling)."""

    def __init__(self, fail_code: str) -> None:
        super().__init__()
        self._fail_code = fail_code

    def create_object(
        self,
        space: str,
        project: str,
        collection_code: str,
        code: str,
        type_code: str,
        properties: dict[str, str],
    ) -> None:
        if code == self._fail_code:
            raise RuntimeError(f"boom on {code}")
        super().create_object(space, project, collection_code, code, type_code, properties)


def test_continue_on_error_records_failure_and_stops_that_collection(
    crate_plan: spec.UploadPlan,
) -> None:
    backend = _FailOnCode("FILE_1_1_RESULTS_MESH_1_MESH_MSH")
    result = executor.execute(crate_plan, backend, continue_on_error=True)

    assert not result.ok
    assert any(where == "1_1" for where, _ in result.failures)
    # The object ordered before the failing one was still written...
    assert backend.object_exists(SPACE, "P", "FILE_1_1_ENVS_DUMMY_YML")
    # ...but nothing ordered after the failure in this (only) collection was.
    assert not backend.object_exists(SPACE, "P", "STEP_1_1_ACTION_4")


def test_fail_fast_propagates(crate_plan: spec.UploadPlan) -> None:
    backend = _FailOnCode("FILE_1_1_RESULTS_MESH_1_MESH_MSH")
    with pytest.raises(RuntimeError, match="boom"):
        executor.execute(crate_plan, backend, continue_on_error=False)
