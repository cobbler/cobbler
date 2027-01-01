"""
Tests that validate the functionality of the module that is responsible for the power management of systems.
"""

from typing import List
from unittest.mock import MagicMock

import pytest

from cobbler.power_manager import PowerManager


def _create_system(power_options: str) -> MagicMock:
    system = MagicMock()
    system.power.type = "ipmilan"
    system.power.address = "192.168.1.1"
    system.power.user = "test-user"
    system.power.password = "test-password"
    system.power.id = ""
    system.power.identity_file = ""
    system.power.options = power_options
    return system


def _get_power_options(power_input: str) -> List[str]:
    """
    Return all stdin lines for the fence agent that are not part of the standard Cobbler power configuration.
    """
    return [
        line
        for line in power_input.splitlines()
        if not line.startswith(
            ("action=", "ip=", "username=", "plug=", "password=", "identity-file=")
        )
    ]


@pytest.mark.parametrize(
    "power_options,expected_lines",
    [
        ("", []),
        ("option1=test", ["option1=test"]),
        (
            "option1=test option2=test",
            ["option1=test", "option2=test"],
        ),
        (
            "option1=test1 option2='test 2' option3=\"test 3\"",
            ["option1=test1", "option2=test 2", "option3=test 3"],
        ),
    ],
)
def test_get_power_input_options(power_options: str, expected_lines: List[str]):
    """
    Test that all configured power options are handed over to the fence agent, one option per stdin line.
    """
    # Arrange
    power_manager = PowerManager(MagicMock())
    system = _create_system(power_options)

    # Act
    # pylint: disable-next=protected-access
    result = power_manager._get_power_input(system, "on")  # type: ignore[reportPrivateUsage]

    # Assert
    assert _get_power_options(result) == expected_lines
