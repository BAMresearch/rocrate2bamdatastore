"""The mapping: property assembly and the string→openBIS-type conversion at the write boundary."""

import typing

from rocrate2openbis import mapping


def test_boolean_properties_are_coerced_to_python_bool() -> None:
    entry = mapping.entry_properties(
        name="mesh.msh",
        sha256="abc",
        size=10,
        encoding_format="model/mesh",
        preview=None,
        produced_by=(),
        consumed_by=(),
        shared_run_count=1,
    )
    assert entry[mapping.PROP_SHOW_IN_OVERVIEW] == "false"  # plan keeps it a string
    converted = mapping.to_backend_properties(entry)
    assert converted[mapping.PROP_SHOW_IN_OVERVIEW] is False  # ...but bool at the backend
    assert isinstance(converted[mapping.PROP_NAME], str)  # non-boolean untouched


def test_finished_flag_coerced_true() -> None:
    step = mapping.step_properties(
        rule_name="create_mesh",
        start_time="2026-06-30 18:59:12.000000",
        end_time="2026-06-30 18:59:13.000000",
        tools=(),
        action_id="#s1",
        negative_duration=False,
    )
    assert step[mapping.FINISHED_FLAG] == "true"
    assert mapping.to_backend_properties(step)[mapping.FINISHED_FLAG] is True


def test_non_boolean_values_pass_through() -> None:
    props = {"$name": "x", "notes": "true things happened", mapping.FINISHED_FLAG: "false"}
    converted = mapping.to_backend_properties(props)
    assert converted["$name"] == "x"
    assert converted["notes"] == "true things happened"  # not a boolean property → unchanged
    assert converted[mapping.FINISHED_FLAG] is False
