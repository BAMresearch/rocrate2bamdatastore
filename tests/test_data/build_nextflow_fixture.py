"""Build the trimmed Nextflow RO-Crate test fixture.

Companion to ``build_fixture.py`` (which trims the Snakemake/metadata4ing crate). This one trims a
crate produced by **Nextflow** for the same Fenics example, so the uploader can be checked against a
crate from a different workflow tool — the tool-agnosticism claim in IMPLEMENTATION_PLAN.md §1.

Same principle as the Snakemake fixture: **all metadata verbatim**, only the heavy result payloads
replaced with tiny stubs. The Nextflow crate additionally carries undeclared working state
(``work/``, ``.nextflow/``, ``__pycache__/``) which is kept structurally — the uploader never reads
it, but dropping it would make the fixture less faithful to what Nextflow actually emits.

    python tests/test_data/build_nextflow_fixture.py                 # default source and output
    python tests/test_data/build_nextflow_fixture.py --source X --out Y
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = REPO_ROOT / "Fenics-1_1.zip"
DEFAULT_OUT = Path(__file__).resolve().parent / "fenics_nextflow_rocrate.zip"

# Suffixes whose content is bulk numerical result data — stubbed, never inspected by the uploader.
_HEAVY_SUFFIXES: tuple[str, ...] = (".msh", ".vtu", ".pvtu", ".vtk", ".pyc")


def _stub_zip(name: str) -> bytes:
    """A minimal valid zip standing in for a zipped result bundle."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("STUBBED.txt", f"result payload removed for the test fixture ({name})\n")
    return buf.getvalue()


def _stub_for(name: str) -> bytes | None:
    """Return stub bytes for a heavy payload file, or None to keep the file verbatim."""
    if name.endswith("solution_field_data.zip"):
        return _stub_zip(name)
    if name.endswith(_HEAVY_SUFFIXES):
        return f"(stubbed for the test fixture: {name})\n".encode()
    return None


def build(source: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as src:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for name in src.namelist():
                payload = _stub_for(name)
                dst.writestr(name, payload if payload is not None else src.read(name))
    before = source.stat().st_size / 1024
    after = out.stat().st_size / 1024
    print(f"wrote {out} ({after:.0f} kB, from {before:.0f} kB) from {source}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(f"source crate not found: {args.source}\nPass --source.")
    build(args.source, args.out)


if __name__ == "__main__":
    main()
