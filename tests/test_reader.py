"""The reader: crate root discovery, profile extraction, and error handling."""

import pathlib
import typing

import pytest
import rdflib

from rocrate2openbis.crate import parser, reader


def test_open_crate_from_zip(crate_zip: pathlib.Path) -> None:
    with reader.open_crate(crate_zip) as raw:
        assert raw.profile == "provenance-run-crate-0.5"
        assert (raw.root / "ro-crate-metadata.json").is_file()
        assert isinstance(raw.graph, list) and raw.graph
        # The RDF form is what the parser queries (§15); it is always attached and non-empty.
        assert isinstance(raw.rdf, rdflib.Graph) and len(raw.rdf) > 0


def test_open_crate_from_directory(crate_dir: pathlib.Path) -> None:
    with reader.open_crate(crate_dir) as raw:
        assert raw.profile == "provenance-run-crate-0.5"
        assert raw.root == crate_dir


def test_missing_source_raises_crate_error(tmp_path: pathlib.Path) -> None:
    with pytest.raises(reader.CrateError):
        with reader.open_crate(tmp_path / "does_not_exist.zip"):
            pass


def test_reader_and_parser_source_are_generic() -> None:
    # The artifact-specific string must never leak into the parsing code (IMPLEMENTATION_PLAN.md §4).
    for module in (reader, parser):
        source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
        assert "Fenics" not in source
