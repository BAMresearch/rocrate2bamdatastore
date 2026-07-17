"""The in-memory FakeBackend: get-or-create semantics and dataset/link bookkeeping."""

import pathlib
import typing

from rocrate2openbis.backend import base
from rocrate2openbis.backend.fake_backend import FakeBackend


def test_fake_backend_satisfies_the_protocol() -> None:
    assert isinstance(FakeBackend(), base.Backend)


def test_get_or_create_reports_creation_once() -> None:
    backend = FakeBackend()
    assert backend.get_or_create_project("S", "P") is True
    assert backend.get_or_create_project("S", "P") is False  # second call is a no-op
    assert backend.get_or_create_collection("S", "P", "RUN_1", "COLLECTION") is True
    assert backend.get_or_create_collection("S", "P", "RUN_1", "COLLECTION") is False


def test_object_and_dataset_bookkeeping(tmp_path: pathlib.Path) -> None:
    backend = FakeBackend()
    assert backend.object_exists("S", "P", "FILE_X") is False
    backend.create_object("S", "P", "RUN_1", "FILE_X", "ENTRY", {"$name": "x"})
    assert backend.object_exists("S", "P", "FILE_X") is True

    src = tmp_path / "x.json"
    src.write_text("{}", encoding="utf-8")
    assert backend.object_has_dataset("S", "P", "FILE_X", "RAW_DATA") is False
    backend.attach_dataset("S", "P", "FILE_X", "RAW_DATA", src)
    assert backend.object_has_dataset("S", "P", "FILE_X", "RAW_DATA") is True
    assert backend.attached_files == [("FILE_X", "RAW_DATA", src)]


def test_codes_are_unique_per_space_not_globally() -> None:
    backend = FakeBackend()
    backend.create_object("S1", "P", "C", "FILE_X", "ENTRY", {})
    # The same code in a different space is a different object (mirrors openBIS §8).
    assert backend.object_exists("S2", "P", "FILE_X") is False
