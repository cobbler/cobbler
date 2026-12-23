"""
Tests that validate the functionality of the module that is responsible for power management of systems.
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from cobbler.power_manager import PowerManager


def _create_system(user: str, password: str) -> MagicMock:
    system = MagicMock()
    system.power.type = "ipmilan"
    system.power.address = "192.168.1.1"
    system.power.id = ""
    system.power.identity_file = ""
    system.power.options = ""
    system.power.user = user
    system.power.password = password
    return system


def _get_credentials(power_input: str) -> List[str]:
    return [
        line
        for line in power_input.splitlines()
        if line.startswith(("username=", "password="))
    ]


@pytest.mark.parametrize(
    "system_user,system_password,overrides,expected_result",
    [
        ("sys", "syspw", {}, ["username=sys", "password=syspw"]),
        (
            "sys",
            "syspw",
            {"user": "cli", "password": "clipw"},
            ["username=cli", "password=clipw"],
        ),
        ("sys", "syspw", {"user": "cli"}, ["username=cli", "password=syspw"]),
        ("sys", "syspw", {"password": "clipw"}, ["username=sys", "password=clipw"]),
        (
            "",
            "",
            {"user": "cli", "password": "clipw"},
            ["username=cli", "password=clipw"],
        ),
        ("sys", "syspw", {"user": "", "password": ""}, []),
    ],
)
def test_get_power_input_credentials(
    system_user: str,
    system_password: str,
    overrides: Dict[str, Any],
    expected_result: List[str],
):
    """
    Test that a given user or password takes precedence over the value which is stored in the system.
    """
    # Arrange
    power_manager = PowerManager(MagicMock())
    system = _create_system(system_user, system_password)

    # Act
    # pylint: disable-next=protected-access
    result = power_manager._get_power_input(system, "on", **overrides)  # type: ignore[reportPrivateUsage]

    # Assert
    assert _get_credentials(result) == expected_result


@pytest.mark.parametrize(
    "system_user,system_password,expected_result",
    [
        ("", "", ["username=env", "password=envpw"]),
        ("sys", "syspw", ["username=sys", "password=syspw"]),
    ],
)
def test_power_on_credentials_environment(
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
    system_user: str,
    system_password: str,
    expected_result: List[str],
):
    """
    Test that the environment variables are only used if the system has no credentials.
    """
    # Arrange
    monkeypatch.setenv("COBBLER_POWER_USER", "env")
    monkeypatch.setenv("COBBLER_POWER_PASS", "envpw")
    mocker.patch(
        "cobbler.power_manager.get_power_command", return_value="/sbin/fence_ipmilan"
    )
    mock_subprocess = mocker.patch(
        "cobbler.power_manager.utils.subprocess_sp", return_value=("", 0)
    )
    power_manager = PowerManager(MagicMock())

    # Act
    power_manager.power_on(_create_system(system_user, system_password))

    # Assert
    mock_subprocess.assert_called_once()
    power_input = mock_subprocess.call_args.kwargs["process_input"]
    assert _get_credentials(power_input) == expected_result
