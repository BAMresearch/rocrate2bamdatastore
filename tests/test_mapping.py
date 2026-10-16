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
    )
    assert entry[mapping.PROP_SHOW_IN_OVERVIEW] == "false"  # plan keeps it a string
    converted = mapping.to_backend_properties(entry)
    assert converted[mapping.PROP_SHOW_IN_OVERVIEW] is False  # ...but bool at the backend
    assert isinstance(converted[mapping.PROP_NAME], str)  # non-boolean untouched


def test_finished_flag_coerced_true() -> None:
    step = mapping.step_properties(
        name="create_mesh_2",
        start_time="2026-06-30 18:59:12.000000",
        end_time="2026-06-30 18:59:13.000000",
        tools=(),
        action_id="#s1",
    )
    assert step[mapping.FINISHED_FLAG] == "true"
    assert mapping.to_backend_properties(step)[mapping.FINISHED_FLAG] is True


def test_non_boolean_values_pass_through() -> None:
    props = {"$name": "x", "notes": "true things happened", mapping.FINISHED_FLAG: "false"}
    converted = mapping.to_backend_properties(props)
    assert converted["$name"] == "x"
    assert converted["notes"] == "true things happened"  # not a boolean property → unchanged
    assert converted[mapping.FINISHED_FLAG] is False


def test_step_without_times_omits_the_date_properties() -> None:
    """A step whose crate declares no times gets *no* date property, not an empty one.

    58 of the 59 Nextflow actions are in this state (§17.7). openBIS is expected to reject ``""``
    for a TIMESTAMP the way it rejects ``"false"`` for a BOOLEAN (§5a), and the offline fake backend
    cannot catch that — so the absence is asserted here instead.
    """
    properties = mapping.step_properties(
        name="GenerateMesh (mesh_2)",
        start_time=None,
        end_time=None,
        tools=[],
        action_id="#task/abc/mesh.msh",
    )
    assert mapping.START_DATE not in properties
    assert mapping.END_DATE not in properties
    assert properties[mapping.FINISHED_FLAG] == "true"


def test_step_with_unparseable_time_omits_rather_than_passing_it_through() -> None:
    """An unparseable value must not reach openBIS verbatim — the old code passed it straight on."""
    properties = mapping.step_properties(
        name="GenerateMesh_13",
        start_time="not a timestamp",
        end_time="2026-09-28T10:56:31.406+00:00",
        tools=[],
        action_id="#action/4",
    )
    assert mapping.START_DATE not in properties
    # The parseable sibling is unaffected: one bad value does not blank the other.
    assert properties[mapping.END_DATE] == "2026-09-28 12:56:31 +0200"
