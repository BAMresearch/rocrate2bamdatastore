"""Build the trimmed RO-Crate test fixture from the real fenics crate.

The real crate (``fenics-aggregate-rocrate/fenics_rocrate.zip``, ~120 MB) is too large to commit.
This script produces a small fixture that keeps the full nested structure and **all metadata
verbatim**, replacing only the heavy payload files (``mesh.msh``, ``solution_field_data.zip``)
with tiny stubs. Re-run it whenever the real crate changes.

    python tests/test_data/build_fixture.py                    # default source and output
    python tests/test_data/build_fixture.py --source X --out Y
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = REPO_ROOT / "fenics-aggregate-rocrate" / "fenics_rocrate.zip"
DEFAULT_OUT = Path(__file__).resolve().parent / "fenics_rocrate.zip"

# The bytes that stand in for a stubbed mesh.msh.
STUB_MESH = b"$MeshFormat\n(stubbed for the test fixture)\n$EndMeshFormat\n"


def _stub_zip() -> bytes:
    """A minimal valid zip standing in for solution_field_data.zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("STUBBED.txt", "solution field data removed for the test fixture\n")
    return buf.getvalue()


def _stub_for(name: str) -> bytes | None:
    """Return stub bytes for a heavy payload file, or None to keep the file verbatim."""
    base = name.rsplit("/", 1)[-1]
    if base.endswith(".msh"):
        return STUB_MESH
    if base == "solution_field_data.zip":
        return _stub_zip()
    return None


def _trim_subcrate(data: bytes) -> bytes:
    """Return a trimmed copy of one per-run subcrate zip."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for name in src.namelist():
                payload = _stub_for(name)
                dst.writestr(name, payload if payload is not None else src.read(name))
    return out.getvalue()


def build(source: Path, out: Path) -> None:
    with zipfile.ZipFile(source) as src:
        entries = [(name, src.read(name)) for name in src.namelist()]
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name, data in entries:
            # A .zip entry at the aggregate level is a nested per-run subcrate → trim it.
            dst.writestr(name, _trim_subcrate(data) if name.endswith(".zip") else data)
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} kB) from {source}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(
            f"source crate not found: {args.source}\n"
            "Place the real fenics_rocrate.zip there, or pass --source."
        )
    build(args.source, args.out)


if __name__ == "__main__":
    main()
