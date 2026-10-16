"""The ``--dry-run`` text renderer.

Narrow on purpose: the renderer is covered end-to-end through the CLI tests, so what is worth
pinning separately is the one place it could *misreport* the plan — printing a property label for a
property the plan does not contain.
"""

import typing

from rocrate2openbis import mapping
from rocrate2openbis.plan import render, spec


def _plan(step: spec.ObjectSpec) -> spec.UploadPlan:
    """Wrap one step in the smallest valid plan."""
    return spec.UploadPlan(
        space="S",
        project="P",
        crate_name="crate",
        profile=None,
        collections=[
            spec.CollectionSpec(
                code="RUN_X", collection_type=mapping.COLLECTION_TYPE, objects=[step]
            )
        ],
    )


def _step(properties: dict[str, str]) -> spec.ObjectSpec:
    return spec.ObjectSpec(
        code="STEP_RUN_X_ACTION_1",
        object_type=mapping.STEP_TYPE,
        collection="RUN_X",
        name="GenerateMesh_1",
        kind=spec.STEP_KIND,
        properties=properties,
    )


def test_absent_dates_are_not_rendered_as_empty_values() -> None:
    """A step with no date properties must not print a bare ``start_date`` label.

    The property is *omitted* from the plan when the crate declares no usable time (§17.7), and the
    dry-run is the user's only view of what will be written — showing ``start_date`` with nothing
    after it reads as "an empty value will be sent", which is exactly what the fix avoids.
    """
    text = render.render_text(_plan(_step({mapping.FINISHED_FLAG: "true"})))
    assert "finished_flag true" in text
    assert "start_date" not in text
    assert "end_date" not in text


def test_present_dates_are_rendered() -> None:
    text = render.render_text(
        _plan(
            _step(
                {
                    mapping.START_DATE: "2026-09-28 12:56:31 +0200",
                    mapping.END_DATE: "2026-09-28 12:56:38 +0200",
                    mapping.FINISHED_FLAG: "true",
                }
            )
        )
    )
    assert "start_date 2026-09-28 12:56:31 +0200" in text
    assert "end_date 2026-09-28 12:56:38 +0200" in text


def test_a_partially_dated_step_renders_only_the_date_it_has() -> None:
    """One parseable timestamp and one not — the renderer shows the survivor, not a blank pair."""
    text = render.render_text(
        _plan(_step({mapping.END_DATE: "2026-09-28 12:56:38 +0200", mapping.FINISHED_FLAG: "true"}))
    )
    assert "end_date 2026-09-28 12:56:38 +0200" in text
    assert "start_date" not in text


def test_render_text_is_a_str() -> None:
    """Guard the signature the CLI depends on (it prints the return value directly)."""
    result: typing.Any = render.render_text(_plan(_step({mapping.FINISHED_FLAG: "true"})))
    assert isinstance(result, str)
