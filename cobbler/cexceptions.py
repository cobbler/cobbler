"""
Custom exceptions for Cobbler
"""

from typing import Any, Iterable

# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2006-2009, Red Hat, Inc and Others
# SPDX-FileCopyrightText: Michael DeHaan <michael.dehaan AT gmail>


class CobblerException(Exception):
    """
    This is the default Cobbler exception where all other exceptions are inheriting from.
    """

    def __init__(self, value: Any, *args: Iterable[str]):
        """
        Default constructor for the Exception.

        Bad example: ``CobblerException("Profile %s not found" % profile_name)``

        Good example: ``CobblerException("Profile %s not found", profile_name)``

        :param value: The string representation of the Exception. Do not glue strings and pass them as one. Instead pass
                      them as params and let the constructor of the Exception build the string like (same as it should
                      be done with logging calls). Example see above.
        :param args: Optional arguments which replace a ``%s`` in a Python string.
        """
        self.value = value % args
        # this is a hack to work around some odd exception handling in older pythons
        self.from_cobbler = 1

    def __str__(self) -> str:
        """
        This is the string representation of the base Cobbler Exception.
        :return: self.value as a string represented.
        """
        return repr(self.value)


class CX(CobblerException):
    """
    This is a general exception which gets thrown often inside Cobbler.
    """


class CobblerItemNotFoundError(CX):
    """
    Raised when a requested Cobbler item (or a referenced parent/menu) does not exist.
    """


class CobblerDuplicateItemError(CX):
    """
    Raised when an item with the same name or a conflicting unique index already exists.
    """


class CobblerValidationError(CX):
    """
    Raised when item data or a configuration value fails Cobbler's validation.
    """


class CobblerModuleLoadError(CX):
    """
    Raised when a configured Cobbler plugin/module cannot be resolved or loaded.
    """


class CobblerSerializerError(CX):
    """
    Raised when reading from or writing to Cobbler's item storage backend fails.
    """


class CobblerReposyncError(CX):
    """
    Raised when synchronizing one or more yum/apt repositories fails.
    """


class CobblerAuthorizationError(CX):
    """
    Raised when a remote API caller is not authorized for the requested operation.
    """


# All specific exceptions inherit from CX so that existing ``except CX`` handlers
# and callers catching CobblerException keep working unchanged.
