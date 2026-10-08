"""The parser: dependency ordering, verbatim timestamps, file filtering.

Runs against the fixture generated from ``example/snakemake_wf`` by
``tests/test_data/build_fixtures.py``. Assertions are written in terms of that workflow's rules
(``GenerateMesh`` → ``RunSimulation`` → ``PostProcessing`` → ``Convergence_plot``).
"""

import pathlib
import typing

from rocrate2openbis.crate import parser, reader


def test_steps_ordered_by_dependency(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    order = [s.raw_name for s in crate.steps]
    # Within one mesh branch the data dependency must be respected, whatever the job ids say
    # (HANDOVER §4.4: snakemake job ids are not an ordering).
    assert order.index("GenerateMesh_4") < order.index("RunSimulation_3")
    assert order.index("RunSimulation_3") < order.index("PostProcessing_2")
    # ...and the plot, which consumes all five branches, comes after every PostProcessing.
    posts = [i for i, n in enumerate(order) if n.startswith("PostProcessing")]
    assert order.index("Convergence_plot_1") > max(posts)


def test_timestamps_are_kept_verbatim(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    step = next(s for s in crate.steps if s.raw_name == "GenerateMesh_4")
    # Byte-identical to the crate. This plugin emits ISO-8601 with an offset — the model stores it
    # unchanged and never parses it (IMPLEMENTATION_PLAN.md §14.1).
    assert step.start_time is not None
    assert step.start_time.startswith("2026-")
    assert "T" in step.start_time and step.start_time.endswith("+00:00")


def test_step_model_has_no_duration(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    assert not hasattr(crate.steps[0], "duration")


def test_raw_name_distinguishes_repeated_rule_invocations(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    # The sweep runs GenerateMesh once per mesh config: the stripped name collides, the raw one
    # does not. §13.6 depends on that for minting distinct step codes.
    generate = [s for s in crate.steps if s.name == "GenerateMesh"]
    assert len(generate) == 5
    assert len({s.raw_name for s in generate}) == 5
    assert len({s.id for s in generate}) == 5


def test_machinery_files_are_not_payload(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    names = {f.id for f in crate.files}
    assert "ro-crate-metadata.json" not in names
    assert not any(n.startswith("provenance.") for n in names)
    assert {"Snakefile", "scripts/meshing.py", "results/mesh_1/mesh.msh"} <= names


def test_tools_are_resolved(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    step = next(s for s in crate.steps if s.raw_name == "GenerateMesh_4")
    tool_names = {t.name for t in step.tools}
    assert "python" in tool_names
    assert all(t.version is not None for t in step.tools)


def test_main_entity_is_the_workflow_file(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    assert crate.main_entity == "Snakefile"


def test_reader_and_parser_source_are_generic() -> None:
    # No producer- or artifact-specific names in the parsing code (IMPLEMENTATION_PLAN.md §4).
    for module in (reader, parser):
        source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
        for forbidden in ("Fenics", "GenerateMesh", "snakemake_wf"):
            assert forbidden not in source
