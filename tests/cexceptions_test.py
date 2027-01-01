"""
Tests for the Cobbler-specific exception hierarchy and its usage at migrated call sites.
"""

import logging
import sqlite3
from types import SimpleNamespace
from typing import List, Type
from unittest.mock import MagicMock

import pytest

from cobbler import validate
from cobbler.actions.reposync import RepoSync
from cobbler.cexceptions import (
    CX,
    CobblerAuthorizationError,
    CobblerDuplicateItemError,
    CobblerException,
    CobblerItemNotFoundError,
    CobblerModuleLoadError,
    CobblerReposyncError,
    CobblerSerializerError,
    CobblerValidationError,
)
from cobbler.cobbler_collections.collection import Collection
from cobbler.items.abstract.base_item import BaseItem
from cobbler.module_loader import ModuleLoader
from cobbler.modules.serializers.sqlite import SQLiteSerializer
from cobbler.remote import CobblerXMLRPCInterface

SPECIFIC_EXCEPTIONS: List[Type[CX]] = [
    CobblerItemNotFoundError,
    CobblerDuplicateItemError,
    CobblerValidationError,
    CobblerModuleLoadError,
    CobblerSerializerError,
    CobblerReposyncError,
    CobblerAuthorizationError,
]


@pytest.mark.parametrize("exception_type", SPECIFIC_EXCEPTIONS)
def test_inherits_from_cx(exception_type: Type[CX]):
    # Arrange
    expected_message = "Item %s not found"

    # Act & Assert
    assert issubclass(exception_type, CX)
    assert issubclass(exception_type, CobblerException)
    with pytest.raises(CX, match="Item test-distro not found"):
        raise exception_type(expected_message, "test-distro")


@pytest.mark.parametrize("exception_type", SPECIFIC_EXCEPTIONS)
def test_message_formatting(exception_type: Type[CX]):
    # Arrange
    expected_message = "Item test-distro not found"

    # Act
    with_args = exception_type("Item %s not found", "test-distro")
    without_args = exception_type("Plain message")

    # Assert
    assert with_args.value == expected_message
    assert str(with_args) == repr(expected_message)
    assert with_args.from_cobbler == 1
    assert without_args.value == "Plain message"
    assert str(without_args) == repr("Plain message")


def test_module_loader_get_module_name():
    # Arrange
    api = MagicMock()
    api.settings.return_value.modules = {}
    loader = ModuleLoader(api)

    # Act & Assert
    with pytest.raises(
        CobblerModuleLoadError,
        match="Cannot find config file setting for: authn.module",
    ):
        loader.get_module_name("authn", "module")


def test_module_loader_get_module_from_file():
    # Arrange
    api = MagicMock()
    api.settings.return_value.modules = {"authn": {"module": "authn.testing"}}
    loader = ModuleLoader(api)
    loader.module_cache = {}

    # Act & Assert
    with pytest.raises(
        CobblerModuleLoadError, match="Failed to load module for authn.module"
    ):
        loader.get_module_from_file("authn", "module")


def test_collection_remove_none():
    # Arrange
    collection = Collection.__new__(Collection)  # type: ignore[var-annotated]

    # Act & Assert
    with pytest.raises(
        CobblerItemNotFoundError, match="cannot delete an object that does not exist"
    ):
        collection.remove(None)  # type: ignore[arg-type]


def test_collection_check_for_duplicate_names():
    # Arrange
    collection = Collection.__new__(Collection)  # type: ignore[var-annotated]
    collection.find = MagicMock(  # type: ignore[method-assign]
        return_value=[SimpleNamespace(uid="existing-uid")]
    )
    new_item = SimpleNamespace(name="duplicate-name", uid="new-uid")

    # Act & Assert
    with pytest.raises(CobblerDuplicateItemError, match="duplicate-name"):
        collection.check_for_duplicate_names(new_item)  # type: ignore[arg-type]


def test_collection_add_single_index_value_conflict():
    # Arrange
    collection = Collection.__new__(Collection)  # type: ignore[var-annotated]

    # Act & Assert
    with pytest.raises(
        CobblerDuplicateItemError, match='index "name" is already in use'
    ):
        collection.add_single_index_value(
            "name", "new-uid", {"name": "other-uid"}, False
        )


def test_base_item_check_if_valid():
    # Arrange
    item = SimpleNamespace(inmemory=True, name="")

    # Act & Assert
    with pytest.raises(CobblerValidationError, match="Name is required"):
        BaseItem.check_if_valid(item)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "path,expected_message",
    [
        ("relative/path", "needs to be an absolute path"),
        (
            "/nonexistent/cobbler/source/tree/path",
            "needs to point to an existing directory",
        ),
    ],
)
def test_validate_source_tree_path(path: str, expected_message: str):
    with pytest.raises(CobblerValidationError, match=expected_message):
        validate.validate_source_tree_path(path)


def test_sqlite_serializer_unnamed_item():
    # Arrange
    serializer = SQLiteSerializer(MagicMock())

    # Act & Assert
    with pytest.raises(CobblerSerializerError, match="name unset for item"):
        serializer.serialize_item(
            MagicMock(), SimpleNamespace(name="")  # type: ignore[arg-type]
        )


def test_sqlite_serializer_missing_item():
    # Arrange
    serializer = SQLiteSerializer(MagicMock())
    serializer.connection = sqlite3.connect(":memory:")

    # Act & Assert
    with pytest.raises(
        CobblerSerializerError, match="was not found in SQLite database"
    ):
        serializer.deserialize_item("distros", "missing-uid")


def test_reposync_overall_failure():
    # Arrange
    sync = RepoSync.__new__(RepoSync)
    sync.logger = logging.getLogger()
    sync.repos = [SimpleNamespace(keep_updated=True, name="test-repo")]  # type: ignore[assignment]
    sync.run_repo = MagicMock(return_value=False)  # type: ignore[method-assign]

    # Act & Assert
    with pytest.raises(CobblerReposyncError, match="overall reposync failed"):
        sync.run()


def test_remote_check_access_denied():
    # Arrange: bypass __init__ so no settings or shared secret files are needed.
    remote = CobblerXMLRPCInterface.__new__(CobblerXMLRPCInterface)
    remote.api = MagicMock()
    remote.api.authorize.return_value = 0
    remote.get_user_from_token = MagicMock(  # type: ignore[method-assign]
        return_value="alice"
    )
    remote._log = MagicMock()  # type: ignore[method-assign]

    # Act & Assert
    with pytest.raises(
        CobblerAuthorizationError, match="authorization failure for user alice"
    ):
        remote.check_access("token", "test")
