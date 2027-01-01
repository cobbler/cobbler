"""
Tests that validate the functionality of the module that is responsible for GRUB functionality.
"""

from typing import Any, Optional

import pytest

from cobbler import grub

from tests.conftest import does_not_raise


@pytest.mark.parametrize(
    "input_file_location,expected_output,expected_exception",
    [
        (None, None, pytest.raises(TypeError)),
        ("ftp://testuri", None, does_not_raise()),
        ("http://testuri", "(http,testuri)/", does_not_raise()),
        ("tftp://testuri", "(tftp,testuri)/", does_not_raise()),
        ("wss://testuri", None, does_not_raise()),
        ("http://10.0.0.1", "(http,10.0.0.1)/", does_not_raise()),
        ("tftp://10.0.0.1", "(tftp,10.0.0.1)/", does_not_raise()),
        (
            "tftp://10.0.0.1/testpath/testpath/",
            "(tftp,10.0.0.1)/testpath/testpath/",
            does_not_raise(),
        ),
        (
            "http://boot.example.com/vmlinuz",
            "(http,boot.example.com)/vmlinuz",
            does_not_raise(),
        ),
        (
            "tftp://boot.example.com/initrd.img",
            "(tftp,boot.example.com)/initrd.img",
            does_not_raise(),
        ),
        ("http://invalid..hostname/", None, pytest.raises(ValueError)),
        ("http://invalid_hostname/", None, pytest.raises(ValueError)),
        ("http://-invalid-hostname/", None, pytest.raises(ValueError)),
        ("http://invalid-hostname-/", None, pytest.raises(ValueError)),
        ("http://10.0.0.1:8080/vmlinuz", None, pytest.raises(ValueError)),
    ],
)
def test_parse_grub_remote_file(
    input_file_location: str, expected_output: Optional[str], expected_exception: Any
):
    # Arrange & Act
    with expected_exception:
        result = grub.parse_grub_remote_file(input_file_location)

        # Assert
        assert result == expected_output
