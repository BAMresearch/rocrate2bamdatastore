"""Deterministic openBIS code minting."""

import typing

from rocrate2openbis.plan import naming


def test_sanitize_uppercases_and_collapses_separators() -> None:
    assert naming.sanitize("_EXTERNAL/parameters_1_1.json") == "EXTERNAL_PARAMETERS_1_1_JSON"
    assert naming.sanitize("create_mesh.py") == "CREATE_MESH_PY"
    assert naming.sanitize("1_1") == "1_1"
    assert naming.sanitize("solution field data") == "SOLUTION_FIELD_DATA"


def test_collection_code_is_prefixed() -> None:
    assert naming.collection_code("1_1") == "RUN_1_1"
    assert naming.collection_code("2_003125") == "RUN_2_003125"


def test_file_code_embeds_the_run_key() -> None:
    # The run key must be in the code, or run 2_1's mesh collides with run 1_1's.
    assert naming.file_code("1_1", "mesh.msh") == "FILE_1_1_MESH_MSH"
    assert naming.file_code("2_1", "mesh.msh") == "FILE_2_1_MESH_MSH"
    assert naming.file_code(naming.SHARED_KEY, "create_mesh.py") == "FILE_WF_CREATE_MESH_PY"


def test_step_code() -> None:
    assert naming.step_code("1_1", "create_mesh") == "STEP_1_1_CREATE_MESH"
    assert naming.step_code("1_1", "benchmark") == "STEP_1_1_BENCHMARK"
