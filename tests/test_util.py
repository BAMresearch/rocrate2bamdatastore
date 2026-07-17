"""Utility modules: timestamp localization/parsing, previews, and hashing."""

import datetime as dt
import pathlib
import typing

from rocrate2openbis.util import hashing, preview, timestamps


def test_localize_attaches_berlin_summer_offset() -> None:
    # openBIS's timezone-aware TIMESTAMP format; June is CEST → +0200, DST-correct via zoneinfo.
    # Sub-second precision is dropped (openBIS TIMESTAMP has none).
    assert timestamps.localize_berlin("2026-06-30 18:59:12.208600") == "2026-06-30 18:59:12 +0200"
    # January is CET → +0100.
    assert timestamps.localize_berlin("2026-01-15 08:00:00").endswith("+0100")


def test_localize_returns_none_for_unparseable() -> None:
    assert timestamps.localize_berlin(None) is None
    assert timestamps.localize_berlin("not a timestamp") is None


def test_parse_detects_inverted_pair() -> None:
    start = timestamps.parse_naive("2026-06-30 18:59:12.208600")
    end = timestamps.parse_naive("2026-06-30 18:59:12.206930")
    assert isinstance(start, dt.datetime) and isinstance(end, dt.datetime)
    assert end < start  # the upstream inverted-timestamp bug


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
