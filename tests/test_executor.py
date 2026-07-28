"""The executor: idempotent get-or-create, dataset attach, linking, resume, continue-on-error."""

import pathlib
import typing

import pytest

from rocrate2openbis import executor
from rocrate2openbis.backend.fake_backend import FakeBackend
from rocrate2openbis.crate import parser, reader
from rocrate2openbis.plan import planner, spec

SPACE = "7.7_ARADERMA"


@pytest.fixture
def plan(crate_zip: pathlib.Path) -> typing.Iterator[spec.UploadPlan]:
    # Built inside the crate context so dataset sources exist on disk for the executor.
    with reader.open_crate(crate_zip) as raw:
        yield planner.build_plan(parser.parse(raw), space=SPACE, project="P", crate_name="c")


def test_execute_writes_the_whole_plan(plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    result = executor.execute(plan, backend)

    assert result.ok
    assert result.created_objects == 87
    assert result.created_collections == 13
    assert result.attached_datasets == 51
    assert len(backend.objects) == 87


def test_execute_is_idempotent(plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(plan, backend)
    second = executor.execute(plan, backend)

    # The exact bug we guard against: a re-run must create nothing.
    assert second.created_objects == 0
    assert second.created_collections == 0
    assert second.attached_datasets == 0
    assert second.skipped_objects == 87
    assert second.skipped_datasets == 51
    assert len(backend.objects) == 87  # no duplicates
    # Links are re-applied every run (same end state, no reads to diff against) — a resume is a
    # no-op for objects/datasets but still re-sets each edge. Asserted so the tradeoff stays visible.
    # The 12 benchmark wrapper steps author no links (no object/result in the crate), so they are
    # not counted here.
    assert second.linked_objects == 25


def test_execute_links_the_mesh_chain_one_side_each(plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(plan, backend)

    create_mesh = backend.object(SPACE, "STEP_1_1_CREATE_MESH")
    run_simulation = backend.object(SPACE, "STEP_1_1_RUN_SIMULATION")
    mesh = backend.object(SPACE, "FILE_1_1_MESH_MSH")

    # mesh.msh is create_mesh's child and run_simulation's parent — one object, chain linked.
    assert "FILE_1_1_MESH_MSH" in create_mesh.children
    assert "FILE_1_1_MESH_MSH" in run_simulation.parents
    # ...and the edge is authored on one side only: the ENTRY itself carries no links.
    assert mesh.parents == ()
    assert mesh.children == ()


def test_execute_leaves_the_benchmark_step_unlinked(plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(plan, backend)

    # The synthetic benchmark step declares no object/result, so it is written with no links at all.
    benchmark = backend.object(SPACE, "STEP_1_1_BENCHMARK")
    assert benchmark.parents == ()
    assert benchmark.children == ()


def test_session_refreshed_between_collections_and_before_linking(plan: spec.UploadPlan) -> None:
    backend = FakeBackend()
    executor.execute(plan, backend)
    # 13 collections (WORKFLOW + 12 runs): a refresh before every collection but the first (12),
    # plus one more before the final linking pass = 13.
    assert backend.session_refreshes == 13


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
    run = model.Run(key="r", root=root, files=files, steps=(step,), main_entity="script.py")
    crate = model.Crate(is_aggregate=False, profile=None, runs=(run,))
    the_plan = planner.build_plan(crate, space=SPACE, project="P", crate_name="c")

    backend = FakeBackend()
    result = executor.execute(the_plan, backend)

    assert result.ok
    missing_obj = backend.object(SPACE, "FILE_R_RESULT_JSON")
    assert missing_obj.dataset_types == set()  # no dataset attached for the absent file
    # ...but the provenance link to it survives.
    assert "FILE_R_RESULT_JSON" in backend.object(SPACE, "STEP_R_RUN").children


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


def test_continue_on_error_records_failure_but_finishes(plan: spec.UploadPlan) -> None:
    backend = _FailOnCode("FILE_1_1_MESH_MSH")
    result = executor.execute(plan, backend, continue_on_error=True)

    assert not result.ok
    assert any("RUN_1_1" == where for where, _ in result.failures)
    # Other runs still got written despite RUN_1_1 failing.
    assert backend.object_exists(SPACE, "P", "STEP_2_1_CREATE_MESH")


def test_fail_fast_propagates(plan: spec.UploadPlan) -> None:
    backend = _FailOnCode("FILE_1_1_MESH_MSH")
    with pytest.raises(RuntimeError, match="boom"):
        executor.execute(plan, backend, continue_on_error=False)
