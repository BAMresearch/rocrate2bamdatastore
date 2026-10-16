"""The Nextflow crate reads end-to-end — the first assertions on the ``nextflow_wf`` fixture.

Runs against the fixture generated from ``example/nextflow_wf`` by ``build_fixtures.py`` with
**nf-prov >= 1.8.0** (IMPLEMENTATION_PLAN.md §17.3): inputs are routed through file params, so the
plugin copies each into the crate with a relative ``<param>/<basename>`` ``@id`` instead of an
absolute ``file://`` launch path. That is what finally lets this crate link — under the older
reporter it was a committed regression target with 0 of 59 steps linked. The parser needed no
Nextflow-specific code: the shared ``links.rq`` already matches the copied-in ``File`` inputs.
"""

import pathlib
import typing

import pytest

from rocrate2openbis.crate import model, parser, reader
from rocrate2openbis.plan import planner, spec

FIXTURE_CRATE: typing.Final[pathlib.Path] = (
    pathlib.Path(__file__).resolve().parent / "test_data" / "nextflow_wf_rocrate.zip"
)


@pytest.fixture(scope="module")
def nextflow_crate() -> model.Crate:
    """The parsed Nextflow crate (model only — the extracted dir is gone once parsing returns)."""
    if not FIXTURE_CRATE.exists():
        pytest.skip(f"fixture missing: {FIXTURE_CRATE} (run build_fixtures.py --only nextflow_wf)")
    with reader.open_crate(FIXTURE_CRATE) as raw:
        return parser.parse(raw)


@pytest.fixture(scope="module")
def nextflow_plan(nextflow_crate: model.Crate) -> spec.UploadPlan:
    """The upload plan built once from the Nextflow fixture."""
    return planner.build_plan(
        nextflow_crate, space="7.7_ARADERMA", project="P", collection="NF_RUN", crate_name="nf"
    )


def test_plan_integrity_holds(nextflow_plan: spec.UploadPlan) -> None:
    # A coherent plan: no dangling parent/child, no duplicate code, no provenance cycle. This is
    # what was impossible while the inputs were unresolved absolute paths.
    nextflow_plan.check_integrity()


def test_no_step_link_is_an_absolute_path(nextflow_crate: model.Crate) -> None:
    for step in nextflow_crate.steps:
        for ref in (*step.inputs, *step.outputs):
            assert not ref.startswith("file://"), ref
            assert not ref.startswith("/"), ref


def test_file_ids_are_all_crate_relative(nextflow_crate: model.Crate) -> None:
    # The only absolute `file://` left in the crate is the `#module/*` tool `url` metadata, which is
    # not a File entity — so no parsed file carries an absolute id.
    for file in nextflow_crate.files:
        assert not file.id.startswith("file://") and not file.id.startswith("/"), file.id


def test_inputs_are_param_copied_with_relative_ids(nextflow_crate: model.Crate) -> None:
    # nf-prov 1.8.0 copies each file param in as `<param>/<basename>`.
    ids = {f.id for f in nextflow_crate.files}
    assert "meshing_script/meshing.py" in ids
    assert {f"mesh{n}_input/input.yaml" for n in range(1, 6)} <= ids


def test_every_real_step_is_linked(nextflow_crate: model.Crate) -> None:
    # The actual claim of the fix: every non-`publish` step has at least one provenance link (was
    # 0 of 59 under nf-prov <= 1.7.0). The synthetic `publish` wrappers are expected to have none.
    real = [s for s in nextflow_crate.steps if not s.is_synthetic]
    assert real, "expected real (non-publish) steps"
    assert all(s.inputs or s.outputs for s in real)


def test_per_mesh_chain_links_through_shared_files(nextflow_crate: model.Crate) -> None:
    # GenerateMesh(mesh_1) produces results/mesh_1/mesh.msh, which RunSimulation(mesh_1) consumes;
    # the plot consumes every mesh's output_post.yaml. Ordering is by data dependency, not job id.
    by_name = {s.raw_name: s for s in nextflow_crate.steps}
    generate = by_name["GenerateMesh (mesh_1)"]
    simulate = by_name["RunSimulation (mesh_1)"]
    shared = set(generate.outputs) & set(simulate.inputs)
    assert any(p.endswith("mesh.msh") for p in shared), shared

    plot = next(s for s in nextflow_crate.steps if s.raw_name == "ConvergencePlot")
    post_inputs = [p for p in plot.inputs if p.endswith("output_post.yaml")]
    assert len(post_inputs) == 5


def test_all_linked_files_resolve_on_disk() -> None:
    # Every path a step references exists in the extracted crate — 0 MISSING (was the whole point:
    # under nf-prov <= 1.7.0 the absolute input ids resolved to nothing). The crate stays open here
    # because this test touches the extracted directory, which open_crate removes on exit.
    if not FIXTURE_CRATE.exists():
        pytest.skip("fixture missing")
    with reader.open_crate(FIXTURE_CRATE) as raw:
        crate = parser.parse(raw)
        referenced = {ref for s in crate.steps for ref in (*s.inputs, *s.outputs)}
        missing = [ref for ref in referenced if not (raw.root / ref).exists()]
    assert not missing, missing
