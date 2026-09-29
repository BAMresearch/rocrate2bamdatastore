"""Deterministic openBIS code minting."""

import typing

from rocrate2openbis.plan import naming


def test_sanitize_uppercases_and_collapses_separators() -> None:
    assert naming.sanitize("_EXTERNAL/parameters_1_1.json") == "EXTERNAL_PARAMETERS_1_1_JSON"
    assert naming.sanitize("create_mesh.py") == "CREATE_MESH_PY"
    assert naming.sanitize("1_1") == "1_1"
    assert naming.sanitize("solution field data") == "SOLUTION_FIELD_DATA"


def test_collection_code_is_the_sanitised_collection_name() -> None:
    assert naming.collection_code("1_1") == "1_1"
    assert naming.collection_code("run 2_1") == "RUN_2_1"


def test_file_code_embeds_the_collection() -> None:
    # The collection must be in the code, or collection A's mesh.msh collides with collection B's.
    assert naming.file_code("1_1", "mesh.msh") == "FILE_1_1_MESH_MSH"
    assert naming.file_code("2_1", "mesh.msh") == "FILE_2_1_MESH_MSH"


def test_file_code_sanitizes_the_full_id_not_just_the_basename() -> None:
    # A workflow that sweeps several configs in one run commonly reuses a generic filename per
    # config directory; the full id must be sanitized in, or those files collide (reported live,
    # 2026-09-28).
    assert naming.file_code("C", "inputs/mesh_4/input.yaml") == "FILE_C_INPUTS_MESH_4_INPUT_YAML"
    assert naming.file_code("C", "inputs/mesh_5/input.yaml") == "FILE_C_INPUTS_MESH_5_INPUT_YAML"


def test_step_code_sanitizes_the_create_action_id() -> None:
    # A CreateAction's @id is the plugin's per-job identifier; the leading '#' sanitizes away.
    assert naming.step_code("1_1", "#processing_step_2") == "STEP_1_1_PROCESSING_STEP_2"
    assert (
        naming.step_code("1_1", "#processing_step_benchmark")
        == "STEP_1_1_PROCESSING_STEP_BENCHMARK"
    )


def test_step_code_disambiguates_repeated_rule_invocations() -> None:
    # A rule invoked once per config in one report (a sweep) mints one code per invocation, because
    # each CreateAction has its own @id (reported live, 2026-09-29). Confirmed stable across
    # independent re-generations of the same report.
    assert naming.step_code("C", "#processing_step_13") == "STEP_C_PROCESSING_STEP_13"
    assert naming.step_code("C", "#processing_step_16") == "STEP_C_PROCESSING_STEP_16"


def test_files_and_steps_share_one_code_convention() -> None:
    # Both kinds are <KIND>_<collection>_<sanitized crate @id> — the only difference is the prefix.
    crate_id = "some/entity_id"
    assert naming.file_code("C", crate_id) == "FILE_C_SOME_ENTITY_ID"
    assert naming.step_code("C", crate_id) == "STEP_C_SOME_ENTITY_ID"
    assert naming.file_code("C", crate_id) == naming.object_code(
        naming.FILE_KIND_PREFIX, "C", crate_id
    )
    assert naming.step_code("C", crate_id) == naming.object_code(
        naming.STEP_KIND_PREFIX, "C", crate_id
    )
