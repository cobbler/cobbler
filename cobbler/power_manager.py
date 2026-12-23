"""
Power management library. Encapsulate the logic to run power management commands so that the Cobbler user does not have
to remember different power management tools syntaxes.  This makes rebooting a system for OS installation much easier.
"""

# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2008-2009, Red Hat, Inc and Others
# SPDX-FileCopyrightText: Michael DeHaan <michael.dehaan AT gmail>

import glob
import json
import logging
import os
import re
import stat
import time
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from cobbler import utils
from cobbler.cexceptions import CX

if TYPE_CHECKING:
    from cobbler.api import CobblerAPI
    from cobbler.items.system import System

# Try the power command 3 times before giving up. Some power switches are flaky.
POWER_RETRIES = 3


def get_power_types() -> List[str]:
    """
    Get possible power management types.

    :returns: Possible power management types
    """

    power_types: List[str] = []
    fence_files = glob.glob("/usr/sbin/fence_*") + glob.glob("/sbin/fence_*")
    for fence in fence_files:
        fence_name = os.path.basename(fence).replace("fence_", "")
        if fence_name not in power_types:
            power_types.append(fence_name)
    power_types.sort()
    return power_types


def validate_power_type(power_type: str) -> None:
    """
    Check if a power management type is valid.

    :param power_type: Power management type.
    :raise CX: if power management type is invalid
    """

    power_types = get_power_types()
    if not power_types:
        raise CX("you need to have fence-agents installed")
    if power_type not in power_types:
        raise CX(f"power management type must be one of: {','.join(power_types)}")


def get_power_command(power_type: str) -> Optional[str]:
    """
    Get power management command path

    :param power_type: power management type
    :returns: power management command path
    """

    if power_type:
        # try /sbin, then /usr/sbin
        power_path1 = f"/sbin/fence_{power_type}"
        power_path2 = f"/usr/sbin/fence_{power_type}"
        for power_path in (power_path1, power_path2):
            if os.path.isfile(power_path) and os.access(power_path, os.X_OK):
                return power_path
    return None


class PowerManager:
    """
    Handles power management in systems
    """

    def __init__(self, api: "CobblerAPI"):
        """
        Constructor. Stores a reference to the Cobbler API and its settings, which are used to look up the
        power-management configuration of systems when power actions are executed.

        :param api: The Cobbler API instance to use for resolving settings and system information.
        """
        self.api = api
        self.settings = api.settings()
        self.logger = logging.getLogger()

    def _check_power_conf(
        self,
        system: "System",
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Prints a warning for invalid power configurations.

        :param user: The username for the power command of the system. This overrules the one specified in the system.
        :param password: The password for the power command of the system. This overrules the one specified in the
                         system.
        :param system: Cobbler system
        """

        if (system.power.password or password) and system.power.identity_file:
            self.logger.warning("Both password and identity-file are specified")
        if system.power.identity_file:
            ident_path = Path(system.power.identity_file)
            if not ident_path.exists():
                self.logger.warning(
                    "identity-file %s does not exist", system.power.identity_file
                )
            else:
                ident_stat = stat.S_IMODE(ident_path.stat().st_mode)
                if (ident_stat & stat.S_IRWXO) or (ident_stat & stat.S_IRWXG):
                    self.logger.warning(
                        "identity-file %s must not be read/write/exec by group or others",
                        system.power.identity_file,
                    )
        if not system.power.address:
            self.logger.warning("power-address is missing")
        if not (system.power.user or user):
            self.logger.warning("power-user is missing")
        if not (system.power.password or password) and not system.power.identity_file:
            self.logger.warning(
                "neither power-identity-file nor power-password specified"
            )

    def _get_power_input(
        self,
        system: "System",
        power_operation: str,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> str:
        """
        Creates an option string for the fence agent from the system data. This is an internal method.

        :param system: Cobbler system
        :param power_operation: power operation. Valid values: on, off, status. Rebooting is implemented as a set of 2
                                operations (off and on) in a higher level method.
        :param user: user to override system.power_user
        :param password: password to override system.power_pass
        :return: The option string for the fencer agent.
        """

        self._check_power_conf(system, user, password)
        power_user = system.power.user if user is None else user
        power_password = system.power.password if password is None else password
        power_input = ""
        if not power_operation or power_operation not in ["on", "off", "status"]:
            raise CX("invalid power operation")
        power_input += "action=" + power_operation + "\n"
        if system.power.address:
            power_input += "ip=" + system.power.address + "\n"
        if power_user:
            power_input += "username=" + power_user + "\n"
        if system.power.id:
            power_input += "plug=" + system.power.id + "\n"
        if power_password:
            power_input += "password=" + power_password + "\n"
        if system.power.identity_file:
            power_input += "identity-file=" + system.power.identity_file + "\n"
        if system.power.options:
            power_input += system.power.options + "\n"
        return power_input

    def _power(
        self,
        system: "System",
        power_operation: str,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> Optional[bool]:
        """
        Performs a power operation on a system.
        Internal method

        :param system: Cobbler system
        :param power_operation: power operation. Valid values: on, off, status. Rebooting is implemented as a set of 2
                                operations (off and on) in a higher level method.
        :param user: power management user. If user and password are not supplied, environment variables
                     COBBLER_POWER_USER and COBBLER_POWER_PASS will be used.
        :param password: power management password
        :return: bool/None if power operation is 'status', return if system is on; otherwise, return None
        :raises ValueError: If the system has no power type set.
        :raises CX: If the power command fails or returns unexpected output.
        """

        power_command = get_power_command(system.power.type)
        if not power_command:
            raise ValueError("no power type set for system")

        power_info = {
            "type": system.power.type,
            "address": system.power.address,
            "user": system.power.user,
            "id": system.power.id,
            "options": system.power.options,
            "identity_file": system.power.identity_file,
        }

        self.logger.info("cobbler power configuration is: %s", json.dumps(power_info))

        # if no username/password data, check the environment, empty user/password could be valid
        if not system.power.user and user is None:
            user = os.environ.get("COBBLER_POWER_USER", "")
        if not system.power.password and password is None:
            password = os.environ.get("COBBLER_POWER_PASS", "")

        power_input = self._get_power_input(system, power_operation, user, password)

        self.logger.info("power command: %s", power_command)
        self.logger.info("power command process_input: %s", power_input)

        return_code = -1

        for _ in range(0, POWER_RETRIES):
            output, return_code = utils.subprocess_sp(
                power_command, shell=False, process_input=power_input
            )
            # Allowed return codes: 0, 1, 2
            # pylint: disable-next=line-too-long
            # Source: https://github.com/ClusterLabs/fence-agents/blob/0d8826a0e83ca11dc7be95564c8566aaef6a6ecb/doc/FenceAgentAPI.md#agent-operations-and-return-values
            if power_operation in ("on", "off", "reboot"):
                if return_code == 0:
                    return None
            elif power_operation == "status":
                if return_code in (0, 2):
                    match = re.match(
                        r"^(Status:|.+power\s=)\s(on|off)$",
                        output,
                        re.IGNORECASE | re.MULTILINE,
                    )
                    if match:
                        power_status = match.groups()[1]
                        if power_status.lower() == "on":
                            return True
                        return False
                    error_msg = f"command succeeded (rc={return_code}), but output ('{output}') was not understood"
                    raise CX(error_msg)
            time.sleep(2)

        if not return_code == 0:
            error_msg = f"command failed (rc={return_code}), please validate the physical setup and cobbler config"
            raise CX(error_msg)

        return None

    def power_on(
        self,
        system: "System",
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Powers up a system that has power management configured.

        :param system: Cobbler system
        :param user: power management user
        :param password: power management password
        """

        self._power(system, "on", user, password)

    def power_off(
        self,
        system: "System",
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Powers down a system that has power management configured.

        :param system: Cobbler system
        :param user: power management user
        :param password: power management password
        """

        self._power(system, "off", user, password)

    def reboot(
        self,
        system: "System",
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Reboot a system that has power management configured.

        :param system: Cobbler system
        :param user: power management user
        :param password: power management password
        """

        self.power_off(system, user, password)
        time.sleep(5)
        self.power_on(system, user, password)

    def get_power_status(
        self,
        system: "System",
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> Optional[bool]:
        """
        Get power status for a system that has power management configured.

        :param system: Cobbler system
        :param user: power management user
        :param password: power management password
        :return: if system is powered on
        """

        return self._power(system, "status", user, password)
