"""Utility modules: timestamp localization/parsing, previews, and hashing."""

import pathlib
import typing

from rocrate2openbis.util import hashing, preview, timestamps


def test_naive_timestamp_is_assumed_berlin() -> None:
    # openBIS's timezone-aware TIMESTAMP format; June is CEST → +0200, DST-correct via zoneinfo.
    # Sub-second precision is dropped (openBIS TIMESTAMP has none).
    assert timestamps.to_openbis("2026-06-30 18:59:12.208600") == "2026-06-30 18:59:12 +0200"
    # January is CET → +0100.
    assert timestamps.to_openbis("2026-01-15 08:00:00").endswith("+0100")


def test_aware_timestamp_is_converted_not_reinterpreted() -> None:
    # The Snakemake reporter emits ISO-8601 with an offset. The instant must be preserved: 10:56
    # UTC is 12:56 in Berlin summer time. Reinterpreting the wall-clock reading as local would
    # leave it at 10:56 and silently shift the instant by two hours (§14.2).
    assert timestamps.to_openbis("2026-09-28T10:56:31.406+00:00") == "2026-09-28 12:56:31 +0200"
    # Nextflow emits `Z` with nanosecond precision — same instant, same handling.
    assert timestamps.to_openbis("2026-08-18T13:58:21.659940212Z") == "2026-08-18 15:58:21 +0200"
    # An offset that is already Berlin's survives unchanged.
    assert timestamps.to_openbis("2026-06-30T18:59:12+02:00") == "2026-06-30 18:59:12 +0200"


def test_winter_conversion_uses_cet_not_cest() -> None:
    # Guards against hard-coding +0200: the same UTC clock reading maps to +0100 in January.
    assert timestamps.to_openbis("2026-01-15T08:00:00+00:00") == "2026-01-15 09:00:00 +0100"


def test_returns_none_for_absent_or_unparseable() -> None:
    # None is what makes the mapping *omit* the property rather than send "" (§17.7).
    assert timestamps.to_openbis(None) is None
    assert timestamps.to_openbis("") is None
    assert timestamps.to_openbis("not a timestamp") is None


def test_preview_only_for_structured_text(tmp_path: pathlib.Path) -> None:
    json_file = tmp_path / "params.json"
    json_file.write_text('{"b": 2, "a": 1}', encoding="utf-8")
    rendered = preview.preview(json_file, "application/json")
    assert rendered is not None and '"a": 1' in rendered  # pretty-printed

    binary = tmp_path / "mesh.msh"
    binary.write_bytes(b"\x00\x01\x02binary")
    assert preview.preview(binary, "model/mesh") is None


def test_preview_is_size_capped(tmp_path: pathlib.Path) -> None:
    big = tmp_path / "big.yaml"
    big.write_text("x: " + "y" * (preview.MAX_PREVIEW_BYTES * 2), encoding="utf-8")
    rendered = preview.preview(big, "text/yaml")
    assert rendered is not None
    assert rendered.endswith("… (truncated)")


def test_sha256_is_streaming_stable(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "f.bin"
    target.write_bytes(b"hello world")
    # Known SHA-256 of "hello world".
    assert hashing.sha256_file(target) == (
        "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
    )
