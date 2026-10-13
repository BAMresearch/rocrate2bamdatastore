"""The RDF layer: offline JSON-LD → graph loading, vendored contexts, and the link query (§15).

The whole suite is offline, so these tests double as the guarantee that reading a self-contained
crate never needs the network: the ``@context`` documents are vendored and substituted before
parsing (IMPLEMENTATION_PLAN.md §15.2).
"""

import json
import pathlib
import typing
import urllib.request

import pytest
import rdflib

from rocrate2openbis.crate import parser, rdf, reader
from rocrate2openbis.crate.errors import CrateError


def test_load_rdf_parses_offline_with_a_pinned_http_base(crate_dir: pathlib.Path) -> None:
    graph = rdf.load_rdf(crate_dir / reader.CRATE_METADATA_FILENAME)
    # The arcp/relative-base traps (§15.2) manifest as a near-empty graph; a correct parse is large.
    assert len(graph) > 100
    # Every crate-internal subject resolves against the fixed `http` base, never the CWD.
    subjects = {str(s) for s in graph.subjects()}
    assert any(s.startswith(rdf.CRATE_BASE) for s in subjects)
    assert not any(s.startswith("file://") for s in subjects)


def test_inline_contexts_replaces_remote_urls_with_vendored_copies() -> None:
    document = {
        "@context": "https://w3id.org/ro/crate/1.1/context",
        "@graph": [{"@id": "./", "@type": "Dataset"}],
    }
    inlined = rdf.inline_contexts(document)
    # The remote URL is gone, replaced by a fully local term → IRI mapping.
    assert isinstance(inlined["@context"], dict)
    assert "File" in inlined["@context"]


def test_inline_contexts_keeps_producer_defined_inline_terms() -> None:
    document = {
        "@context": ["https://w3id.org/ro/crate/1.1/context", {"myterm": "http://example.org/x"}],
        "@graph": [],
    }
    inlined = rdf.inline_contexts(document)
    assert inlined["@context"]["myterm"] == "http://example.org/x"


def test_inline_contexts_lets_later_inline_entries_win() -> None:
    # `name` is defined by the vendored ro-crate context; a producer's later inline redefinition
    # must override it, matching JSON-LD's own precedence (§15.2).
    document = {
        "@context": ["https://w3id.org/ro/crate/1.1/context", {"name": "http://example.org/name"}],
        "@graph": [],
    }
    inlined = rdf.inline_contexts(document)
    assert inlined["@context"]["name"] == "http://example.org/name"


def test_unknown_context_raises_rather_than_fetching(tmp_path: pathlib.Path) -> None:
    metadata = tmp_path / reader.CRATE_METADATA_FILENAME
    metadata.write_text(
        json.dumps({"@context": "https://example.org/unknown/context", "@graph": []}),
        encoding="utf-8",
    )
    with pytest.raises(CrateError, match="unknown @context"):
        rdf.load_rdf(metadata)


def test_known_context_parses_without_touching_the_network(
    crate_dir: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The offline guarantee is "non-negotiable" (§15.2): with the vendored contexts substituted,
    # a real crate must parse even if every network fetch is made to blow up.
    def _no_network(*args: typing.Any, **kwargs: typing.Any) -> typing.NoReturn:
        raise AssertionError("parsing a crate must not touch the network")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    graph = rdf.load_rdf(crate_dir / reader.CRATE_METADATA_FILENAME)
    assert len(graph) > 100


def test_load_rdf_raises_crate_error_on_a_missing_file(tmp_path: pathlib.Path) -> None:
    with pytest.raises(CrateError, match="could not read"):
        rdf.load_rdf(tmp_path / "does_not_exist.json")


def test_load_rdf_raises_crate_error_on_invalid_json(tmp_path: pathlib.Path) -> None:
    metadata = tmp_path / reader.CRATE_METADATA_FILENAME
    metadata.write_text("{ not valid json", encoding="utf-8")
    with pytest.raises(CrateError, match="could not read"):
        rdf.load_rdf(metadata)


def test_load_rdf_raises_crate_error_when_document_is_not_an_object(tmp_path: pathlib.Path) -> None:
    metadata = tmp_path / reader.CRATE_METADATA_FILENAME
    metadata.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
    with pytest.raises(CrateError, match="not a JSON object"):
        rdf.load_rdf(metadata)


def test_http_and_https_context_urls_are_equivalent() -> None:
    # The crate may declare either scheme; both must resolve to the same vendored document.
    for url in ("https://w3id.org/ro/crate/1.1/context", "http://w3id.org/ro/crate/1.1/context/"):
        inlined = rdf.inline_contexts({"@context": url, "@graph": []})
        assert "File" in inlined["@context"]


def test_link_query_resolves_a_known_step_chain(crate_zip: pathlib.Path) -> None:
    # The SPARQL link query is what resolves step→file references now (§15.4). A GenerateMesh run
    # consumes its mesh config and produces the mesh; RunSimulation then consumes that mesh.
    with reader.open_crate(crate_zip) as raw:
        crate = parser.parse(raw)
    generate = next(s for s in crate.steps if s.raw_name == "GenerateMesh_4")
    assert any(p.endswith("input.yaml") for p in generate.inputs)
    produced_mesh = next(o for o in generate.outputs if o.endswith("mesh.msh"))
    simulate = next(s for s in crate.steps if s.raw_name == "RunSimulation_3")
    assert produced_mesh in simulate.inputs


def test_schema_namespace_is_http() -> None:
    # The vendored contexts map schema.org as `http`; the queries assume it (a `https` slip yields
    # an empty query result with no error).
    assert isinstance(rdf.SCHEMA, rdflib.Namespace)
    assert str(rdf.SCHEMA) == "http://schema.org/"


def test_query_file_is_packaged() -> None:
    text: typing.Final[str] = parser._query("links.rq")
    assert "CreateAction" in text and "UNION" in text


def test_parsing_is_deterministic(crate_zip: pathlib.Path) -> None:
    # SPARQL/graph iteration is unordered; the parser sorts every result before freezing it into
    # the model, so two parses of the same crate must be identical. Pins that against regressions.
    with reader.open_crate(crate_zip) as raw:
        first = parser.parse(raw)
    with reader.open_crate(crate_zip) as raw:
        second = parser.parse(raw)
    assert [s.raw_name for s in first.steps] == [s.raw_name for s in second.steps]
    assert [(s.id, s.inputs, s.outputs, s.tools) for s in first.steps] == [
        (s.id, s.inputs, s.outputs, s.tools) for s in second.steps
    ]
    assert first.files == second.files
