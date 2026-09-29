"""Build the trimmed single-run RO-Crate test fixture from the real fenics crate.

The real crate (``fenics-aggregate-rocrate/fenics_rocrate.zip``, ~120 MB) is a 12-run aggregate and
too large to commit. Production crates are single-run (IMPLEMENTATION_PLAN.md §13), so the fixture
is **one** per-run subcrate extracted out of the aggregate and trimmed, written as a flat crate
(``ro-crate-metadata.json`` at the zip root) — not nested inside an outer aggregate zip. All
metadata stays verbatim; only the heavy payload files (``mesh.msh``, ``solution_field_data.zip``)
are replaced with tiny stubs. Re-run it whenever the real crate changes.

    python tests/test_data/build_fixture.py                    # default source, run key and output
    python tests/test_data/build_fixture.py --source X --run-key 2_1 --out Y
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = REPO_ROOT / "fenics-aggregate-rocrate" / "fenics_rocrate.zip"
DEFAULT_OUT = Path(__file__).resolve().parent / "fenics_rocrate.zip"
DEFAULT_RUN_KEY = "1_1"


def _stub_mesh(run_key: str) -> bytes:
    """Stub bytes for a mesh.msh."""
    return f"$MeshFormat\n(stubbed for the test fixture, run {run_key})\n$EndMeshFormat\n".encode()


def _stub_zip(run_key: str) -> bytes:
    """A minimal valid zip standing in for solution_field_data.zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "STUBBED.txt", f"solution field data removed for the test fixture (run {run_key})\n"
        )
    return buf.getvalue()


def _stub_for(name: str, run_key: str) -> bytes | None:
    """Return stub bytes for a heavy payload file, or None to keep the file verbatim."""
    base = name.rsplit("/", 1)[-1]
    if base.endswith(".msh"):
        return _stub_mesh(run_key)
    if base == "solution_field_data.zip":
        return _stub_zip(run_key)
    return None


def _find_subcrate(names: list[str], run_key: str) -> str:
    """Locate the one nested subcrate zip under ``<run_key>/`` in the aggregate's namelist.

    Structural, like the reader's own detection (IMPLEMENTATION_PLAN.md §4 pre-§13): any zip file
    under the run key's folder, regardless of its own name.
    """
    candidates = [n for n in names if n.startswith(f"{run_key}/") and n.endswith(".zip")]
    if not candidates:
        raise SystemExit(f"no subcrate zip found under {run_key!r}/ in the source aggregate")
    if len(candidates) > 1:
        raise SystemExit(f"multiple subcrate zips found under {run_key!r}/: {candidates}")
    return candidates[0]


def _trim_subcrate(data: bytes, run_key: str) -> bytes:
    """Return a trimmed copy of one per-run subcrate zip."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for name in src.namelist():
                payload = _stub_for(name, run_key)
                dst.writestr(name, payload if payload is not None else src.read(name))
    return out.getvalue()


def build(source: Path, out: Path, run_key: str) -> None:
    with zipfile.ZipFile(source) as src:
        member = _find_subcrate(src.namelist(), run_key)
        data = src.read(member)
    trimmed = _trim_subcrate(data, run_key)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(trimmed)
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} kB) from {source}::{member}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument(
        "--run-key",
        default=DEFAULT_RUN_KEY,
        help="which per-run subfolder of the aggregate to extract (default: %(default)s)",
    )
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(
            f"source crate not found: {args.source}\n"
            "Place the real fenics_rocrate.zip there, or pass --source."
        )
    build(args.source, args.out, args.run_key)


if __name__ == "__main__":
    main()
