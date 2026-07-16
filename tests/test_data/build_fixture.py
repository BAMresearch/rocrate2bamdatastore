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


def _stub_mesh(run_key: str) -> bytes:
    """Stub bytes for a mesh.msh, made per-run-unique so content-dedup is exercised faithfully.

    In the real crate ``mesh.msh`` differs for every run (12 distinct SHA-256s); the stub must too,
    otherwise the planner's content-based dedup would wrongly hoist it into ``WORKFLOW``.
    """
    return f"$MeshFormat\n(stubbed for the test fixture, run {run_key})\n$EndMeshFormat\n".encode()


def _stub_zip(run_key: str) -> bytes:
    """A minimal valid zip standing in for solution_field_data.zip, made per-run-unique."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "STUBBED.txt", f"solution field data removed for the test fixture (run {run_key})\n"
        )
    return buf.getvalue()


def _stub_for(name: str, run_key: str) -> bytes | None:
    """Return per-run stub bytes for a heavy payload file, or None to keep the file verbatim."""
    base = name.rsplit("/", 1)[-1]
    if base.endswith(".msh"):
        return _stub_mesh(run_key)
    if base == "solution_field_data.zip":
        return _stub_zip(run_key)
    return None


def _trim_subcrate(data: bytes, run_key: str) -> bytes:
    """Return a trimmed copy of one per-run subcrate zip."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for name in src.namelist():
                payload = _stub_for(name, run_key)
                dst.writestr(name, payload if payload is not None else src.read(name))
    return out.getvalue()


def build(source: Path, out: Path) -> None:
    with zipfile.ZipFile(source) as src:
        entries = [(name, src.read(name)) for name in src.namelist()]
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name, data in entries:
            # A .zip entry at the aggregate level is a nested per-run subcrate → trim it.
            # The run key is the name of the directory containing the subcrate zip ("1_1").
            if name.endswith(".zip"):
                run_key = name.split("/")[0]
                dst.writestr(name, _trim_subcrate(data, run_key))
            else:
                dst.writestr(name, data)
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
