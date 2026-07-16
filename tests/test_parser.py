"""The parser: dependency ordering, verbatim timestamps, synthetic detection, file filtering."""

import pathlib
import typing

from rocrate2openbis.crate import model, parser, reader


def _run(crate: model.Crate, key: str) -> model.Run:
    return next(r for r in crate.runs if r.key == key)


def test_steps_ordered_by_dependency_not_job_id(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    real = [s for s in run.steps if not s.is_synthetic]
    # create_mesh is job 2 but must sort *before* run_simulation (job 1) — the reversed-id trap.
    assert [s.name for s in real] == ["create_mesh", "run_simulation"]
    assert [s.job_id for s in real] == [2, 1]


def test_timestamps_are_kept_verbatim(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    create_mesh = next(s for s in run.steps if s.name == "create_mesh")
    # Byte-identical to the crate, and inverted (end precedes start) — HANDOVER §4.2.
    assert create_mesh.start_time == "2026-06-30 18:59:12.208600"
    assert create_mesh.end_time == "2026-06-30 18:59:12.206930"


def test_step_model_has_no_duration(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    assert not hasattr(run.steps[0], "duration")


def test_synthetic_step_detected_structurally(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    synthetic = [s for s in run.steps if s.is_synthetic]
    assert len(synthetic) == 1
    assert synthetic[0].name == "benchmark"
    assert not synthetic[0].inputs and not synthetic[0].outputs
    # ...and the benchmark's interval is the only non-inverted one.
    assert synthetic[0].start_time < synthetic[0].end_time


def test_machinery_files_are_not_payload(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    names = {f.id for f in run.files}
    assert "provenance.jsonld" not in names
    assert "provenance.ttl" not in names
    assert "ro-crate-metadata.json" not in names
    assert {"create_mesh.py", "run_simulation.py", "Snakefile", "mesh.msh"} <= names


def test_tools_resolved_and_snakemake_wrapper_excluded(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        run = _run(parser.parse(raw), "1_1")
    create_mesh = next(s for s in run.steps if s.name == "create_mesh")
    tool_names = {t.name for t in create_mesh.tools}
    assert "python" in tool_names
    assert all(t.version is not None for t in create_mesh.tools)
    # The synthetic step's only instrument is the version-less #snakemake wrapper → no tools.
    benchmark = next(s for s in run.steps if s.is_synthetic)
    assert benchmark.tools == ()
