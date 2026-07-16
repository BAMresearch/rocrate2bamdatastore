"""The parsed, network-free crate model — frozen dataclasses the planner consumes.

These types are a faithful, minimal projection of the RO-Crate ``@graph`` (HANDOVER.md §3). They
carry only what the upload needs and encode the crate's known quirks explicitly:

- Timestamps are kept as **verbatim strings** (`Step.start_time` / `end_time`); they are never
  parsed into a ``datetime`` here, and there is deliberately no ``duration`` — the crate's per-step
  times are inverted (HANDOVER.md §4.2) and any computed duration would be nonsense.
- A step is **synthetic** iff it has neither inputs nor outputs (the plugin's ``benchmark``
  wrapper); this is detected structurally, never by matching the string ``"benchmark"``.
"""

import dataclasses
import pathlib
import typing


@dataclasses.dataclass(frozen=True)
class Tool:
    """A ``SoftwareApplication`` used by a step (e.g. ``python`` 3.12)."""

    id: str
    name: str
    version: str | None


@dataclasses.dataclass(frozen=True)
class FileEntity:
    """A ``File`` declared in the crate. Presence on disk and hashing are resolved by the planner."""

    id: str
    """The ``@id``, which is the crate-relative path (e.g. ``_EXTERNAL/parameters_1_1.json``)."""
    name: str
    """The entity's ``name`` field."""
    encoding_format: str | None
    """The declared ``encodingFormat`` (MIME type), if any."""
    types: tuple[str, ...]
    """The ``@type``, always normalised to a tuple (e.g. ``("File", "ComputationalWorkflow")``)."""

    @property
    def basename(self) -> str:
        """The final path component (``parameters_1_1.json``)."""
        return self.id.rsplit("/", 1)[-1]


@dataclasses.dataclass(frozen=True)
class Step:
    """A ``CreateAction`` — one rule invocation within a run."""

    id: str
    """The ``@id`` (e.g. ``#processing_step_2``)."""
    name: str
    """The rule name with the trailing job id stripped (``create_mesh``)."""
    raw_name: str
    """The verbatim ``CreateAction.name`` (``create_mesh_2``)."""
    job_id: int | None
    """Snakemake's job id, parsed off ``raw_name``; ``None`` for the synthetic step."""
    start_time: str | None
    """``startTime``, byte-identical to the crate; never parsed here."""
    end_time: str | None
    """``endTime``, byte-identical to the crate; never parsed here."""
    inputs: tuple[str, ...]
    """Crate-relative paths of the input files (from ``object`` → ``FormalParameter``)."""
    outputs: tuple[str, ...]
    """Crate-relative paths of the output files (from ``result`` → ``FormalParameter``)."""
    tools: tuple[Tool, ...]
    """The ``SoftwareApplication`` instruments (excluding ``#snakemake``)."""

    @property
    def is_synthetic(self) -> bool:
        """A step with neither inputs nor outputs — the plugin's whole-run wrapper."""
        return not self.inputs and not self.outputs


@dataclasses.dataclass(frozen=True)
class Run:
    """One per-run crate: its extracted directory, its files, and its ordered steps."""

    key: str
    """The run key — the name of the directory that contained the subcrate zip (``1_1``)."""
    root: pathlib.Path
    """The directory the run's files were extracted to (used by the planner to hash them)."""
    files: tuple[FileEntity, ...]
    """Every ``File`` in the run (payloads only; crate machinery is filtered out on parse)."""
    steps: tuple[Step, ...]
    """Steps ordered by data dependency, real steps first, then any synthetic wrapper."""
    main_entity: str | None
    """The ``mainEntity`` ``@id`` — the Snakefile path — identified structurally, not by name."""


@dataclasses.dataclass(frozen=True)
class Crate:
    """A parsed crate: one or more runs, plus a little top-level provenance for display."""

    is_aggregate: bool
    """Whether the input was an aggregate of nested per-run crates."""
    profile: str | None
    """A short label for the RO-Crate profile the crate conforms to, if recognised."""
    runs: tuple[Run, ...]

    def iter_files(self) -> typing.Iterator[tuple[Run, FileEntity]]:
        """Yield every ``(run, file)`` pair across all runs."""
        for run in self.runs:
            for file in run.files:
                yield run, file
