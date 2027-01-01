"""
This is some of the code behind 'cobbler sync': it manages an ISC DHCP server (v4 and/or v6) by rendering
``dhcpd.conf``/``dhcpd6.conf`` from a template, built from the per-system/per-interface DHCP host declarations.
"""

# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2006-2009, Red Hat, Inc and Others
# SPDX-FileCopyrightText: Michael DeHaan <michael.dehaan AT gmail>
# SPDX-FileCopyrightText: John Eckersberg <jeckersb@redhat.com>

import shutil
import time
from typing import TYPE_CHECKING, Any, Dict, Optional, Set

from cobbler import enums, utils
from cobbler.enums import Archs
from cobbler.modules.managers import DhcpManagerModule

if TYPE_CHECKING:
    from cobbler.api import CobblerAPI
    from cobbler.items.distro import Distro
    from cobbler.items.network_interface import NetworkInterface
    from cobbler.items.profile import Profile
    from cobbler.items.system import System
    from cobbler.items.template import Template

MANAGER = None


def register() -> str:
    """
    The mandatory Cobbler module registration hook.

    :return: Always "manage".
    """
    return "manage"


class _IscManager(DhcpManagerModule):
    """
    Manages an ISC DHCP server by writing ``dhcpd.conf``/``dhcpd6.conf`` rendered from a template and restarting
    the ``dhcpd`` service(s).
    """

    @staticmethod
    def what() -> str:
        """
        Static method to identify the manager.

        :return: Always "isc".
        """
        return "isc"

    def __init__(self, api: "CobblerAPI"):
        """
        Constructor.

        :param api: The API instance to resolve all information with.
        """
        super().__init__(api)

        self.settings_file_v4 = utils.dhcpconf_location(enums.DHCP.V4)
        self.settings_file_v6 = utils.dhcpconf_location(enums.DHCP.V6)

        # cache config to allow adding systems incrementally
        self.config: Dict[str, Any] = {}
        self.generic_entry_cnt = 0

    def sync_single_system(self, system: "System"):
        """
        Update the config with data for a single system, write it to the filesysemt, and restart DHCP service.
        :param system: System object to generate the config for.
        """
        if not self.config:
            # cache miss, need full sync for consistent data
            return self.sync()

        profile: Optional["Profile"] = system.get_conceptual_parent()  # type: ignore
        distro: Optional["Distro"] = profile.get_conceptual_parent()  # type: ignore
        blend_data = utils.blender(self.api, False, system)

        system_config = self._gen_system_config(system, blend_data, distro)

        if all(
            mac in self.config.get("dhcp_tags", {}).get(dhcp_tag, {})
            for dhcp_tag, interface in system_config.items()
            for mac in interface
        ):
            # All interfaces in the added system are already cached. Therefore,
            # user might have removed an interface and we don't know which.
            # Trigger full sync.
            return self.sync()

        self.config = utils.merge_dicts_recursive(
            self.config,
            {"dhcp_tags": system_config},
        )
        self.config["date"] = time.asctime(time.gmtime())
        self._write_configs(self.config)
        return self.restart_service()

    def remove_single_system(self, system_obj: "System") -> None:
        """
        Remove a single system's DHCP host declarations from the cached config, write the result to disk and
        restart the DHCP service(s). Unlike the base implementation, this does not trigger a full sync: it edits
        the already-generated config in place for performance.

        :param system_obj: The system to be removed.
        """
        if not self.config:
            self.write_configs()
            return

        profile: Optional["Profile"] = system_obj.get_conceptual_parent()  # type: ignore
        distro: Optional["Distro"] = profile.get_conceptual_parent()  # type: ignore
        blend_data = utils.blender(self.api, False, system_obj)

        system_config = self._gen_system_config(system_obj, blend_data, distro)
        for dhcp_tag, mac_addresses in system_config.items():
            for mac_address in mac_addresses:
                self.config.get("dhcp_tags", {}).get(dhcp_tag, {}).pop(mac_address, "")
        self.config["date"] = time.asctime(time.gmtime())
        self._write_configs(self.config)
        self.restart_service()

    def _gen_system_config(
        self,
        system_obj: "System",
        system_blend_data: Dict[str, Any],
        distro_obj: Optional["Distro"],
    ) -> Dict[str, Any]:
        """
        Generate DHCP config for a single system.

        :param system_obj: System to generate DHCP config for
        :param system_blend_data: utils.blender() data for the System
        :param distro_obj: Optional, is used to access distro-specific information like arch when present
        """
        dhcp_tags: Dict[str, Any] = {"default": {}}
        processed_system_master_interfaces: Set[str] = set()
        ignore_macs: Set[str] = set()
        if not system_obj.is_management_supported(cidr_ok=False):
            self.logger.debug(
                "%s does not meet precondition: MAC, IPv4, or IPv6 address is required.",
                system_obj.name,
            )
            return {}

        profile: Optional["Profile"] = system_obj.get_conceptual_parent()  # type: ignore
        # Use list() to avoid "dictionary changed size during iteration"
        for iface_name, iface_obj in list(system_obj.interfaces.items()):
            iface = iface_obj.to_dict()
            mac = iface_obj.mac_address
            if (
                not self.settings.always_write_dhcp_entries
                and not system_blend_data["netboot_enabled"]
                and iface["static"]
            ):
                continue
            if not mac:
                self.logger.warning("%s has no MAC address", system_obj.name)
                continue

            iface["gateway"] = iface_obj.ipv4.default_gateway or system_obj.gateway
            if iface["interface_type"] in (
                "bond_slave",
                "bridge_slave",
                "bonded_bridge_slave",
            ):
                if iface["interface_master"] not in system_obj.interfaces:
                    # Can't write DHCP entry: master interface does not exist
                    continue

                master_name = iface["interface_master"]
                master_iface = system_obj.interfaces[master_name]
                # There may be multiple bonded interfaces, need composite index
                system_master_name = f"{system_obj.name}-{master_name}"
                if system_master_name not in processed_system_master_interfaces:
                    processed_system_master_interfaces.add(system_master_name)
                else:
                    ignore_macs.add(mac)
                # IPv4
                iface["netmask"] = master_iface.ipv4.netmask
                iface["ip_address"] = master_iface.ipv4.address
                if not iface["ip_address"]:
                    iface["ip_address"] = self._find_ip_addr(
                        system_obj.interfaces, prefix=master_name, ip_version="ipv4"
                    )
                # IPv6
                iface["ipv6_address"] = master_iface.ipv6.address
                if not iface["ipv6_address"]:
                    iface["ipv6_address"] = self._find_ip_addr(
                        system_obj.interfaces, prefix=master_name, ip_version="ipv6"
                    )
                # common
                host = master_iface.dns.name
                dhcp_tag = master_iface.dhcp_tag
            else:
                # TODO: simplify _slave / non_slave branches
                host = iface["dns"]["name"]
                dhcp_tag = iface["dhcp_tag"]

            if distro_obj is not None:
                iface["distro"] = distro_obj.to_dict()
            if profile is not None:
                iface["profile"] = profile.to_dict()  # type: ignore
            if host:
                iface["name"] = f"{host}-{iface_name}"
            else:
                self.generic_entry_cnt += 1
                iface["name"] = f"generic{self.generic_entry_cnt:d}"

            for key in (
                "filename",
                "netboot_enabled",
                "hostname",
                "enable_ipxe",
            ):
                iface[key] = system_blend_data[key]
            iface["next_server_v4"] = system_blend_data["tftp"]["next_server_v4"]
            iface["next_server_v6"] = system_blend_data["tftp"]["next_server_v6"]
            iface["dns"]["name_servers"] = system_blend_data["dns"]["name_servers"]
            iface["owner"] = system_blend_data["name"]
            # esxi
            if distro_obj is not None and distro_obj.os_version.startswith("esxi"):
                iface["filename_esxi"] = (
                    "esxi/system",
                    # config filename can be None
                    system_obj.get_config_filename(
                        interface=iface_name, loader=enums.BootLoader.PXE
                    )
                    or "",
                    "mboot.efi",
                )
            elif distro_obj is not None and not iface["filename"]:
                if distro_obj.arch in (
                    Archs.PPC,
                    Archs.PPC64,
                    Archs.PPC64LE,
                    Archs.PPC64EL,
                ):
                    iface["filename"] = "grub/grub.ppc64le"
                elif distro_obj.arch == Archs.AARCH64:
                    iface["filename"] = "grub/grubaa64.efi"

            if not dhcp_tag:
                dhcp_tag = system_blend_data.get("dhcp_tag", "")
                if dhcp_tag == "":
                    dhcp_tag = "default"
            if dhcp_tag not in dhcp_tags:
                dhcp_tags[dhcp_tag] = {mac: iface}
            else:
                dhcp_tags[dhcp_tag][mac] = iface

        for macs in dhcp_tags.values():
            # Use list() to avoid "dictionary changed size during iteration" when deleting
            for mac in list(macs):
                if mac in ignore_macs:
                    del macs[mac]

        return dhcp_tags

    def _find_ip_addr(
        self,
        interfaces: Dict[str, "NetworkInterface"],
        prefix: str,
        ip_version: str,
    ) -> str:
        """
        Find the first interface whose *name* starts with ``prefix + "."`` and return its ``ip_address``/
        ``ipv6_address`` attribute for ``ip_version``, or an empty string if no interface matches or has that
        attribute.

        :param interfaces: The interfaces to search, keyed by name.
        :param prefix: The interface-name prefix to match (e.g. a bonded/bridged master interface's name).
        :param ip_version: Either ``"ipv4"`` or ``"ipv6"``.
        """

        if ip_version.lower() == "ipv4":
            attr_name = "ip_address"
        elif ip_version.lower() == "ipv6":
            attr_name = "ipv6_address"
        else:
            return ""

        for name, obj in interfaces.items():
            if name.startswith(prefix + ".") and hasattr(obj, attr_name):
                return getattr(obj, attr_name)
        return ""

    def gen_full_config(self) -> Dict[str, Any]:
        """Generate DHCP configuration for all systems."""
        dhcp_tags: Dict[str, Any] = {"default": {}}
        self.generic_entry_cnt = 0
        for system in self.systems:
            profile: Optional["Profile"] = system.get_conceptual_parent()  # type: ignore
            if profile is None:
                continue
            distro: Optional["Distro"] = profile.get_conceptual_parent()  # type: ignore
            blended_system = utils.blender(self.api, False, system)
            new_tags = self._gen_system_config(system, blended_system, distro)
            dhcp_tags = utils.merge_dicts_recursive(dhcp_tags, new_tags)

        metadata = {
            "date": time.asctime(time.gmtime()),
            "cobbler_server": f"{self.settings.server}:{self.settings.http_port}",
            "next_server_v4": self.settings.next_server_v4,
            "next_server_v6": self.settings.next_server_v6,
            "dhcp_tags": dhcp_tags,
        }
        return metadata

    def _write_config(
        self,
        config_data: Dict[Any, Any],
        template_file: str,
        settings_file: str,
    ) -> None:
        """Render and write a single DHCP config file (v4 or v6) using the template tagged ``template_file``.

        :param config_data: DHCP data to write.
        :param template_file: The location of the DHCP template.
        :param settings_file: The location of the final config file.
        """
        search_result = self.api.find_template(True, False, tags=template_file)
        if search_result is None or not isinstance(search_result, list):
            raise TypeError("Search result for DHCP Template must of of type list!")
        dhcp_template: Optional["Template"] = None
        for template in search_result:
            if enums.TemplateTag.ACTIVE.value in template.tags:
                dhcp_template = template
                break
            if enums.TemplateTag.DEFAULT.value in template.tags:
                dhcp_template = template

        if dhcp_template is None:
            raise ValueError(
                "Neither specific nor default DHCP template could be found inside Cobbler!"
            )

        self.logger.info("Writing %s", settings_file)
        self.api.templar.render(
            dhcp_template.content,
            config_data.copy(),  # template rendering changes the passed dict
            settings_file,
        )

    def write_v4_config(
        self,
        config_data: Optional[Dict[Any, Any]] = None,
    ):
        """Write DHCP files for IPv4.

        :param config_data: DHCP data to write.
        :raises ValueError: Raised if ``config_data`` is empty or no DHCPv4 template could be found.
        """
        if not config_data:
            raise ValueError("No config to write.")
        self._write_config(
            config_data,
            enums.TemplateTag.DHCPV4.value,
            self.settings_file_v4,
        )

    def write_v6_config(
        self,
        config_data: Optional[Dict[Any, Any]] = None,
    ):
        """Write DHCP files for IPv6.

        :param config_data: DHCP data to write.
        :raises ValueError: Raised if ``config_data`` is empty or no DHCPv6 template could be found.
        """
        if not config_data:
            raise ValueError("No config to write.")
        self._write_config(
            config_data,
            enums.TemplateTag.DHCPV6.value,
            self.settings_file_v6,
        )

    def restart_dhcp(self, service_name: str, version: int) -> int:
        """
        This syncs the dhcp server with it's new config files.
        Basically this restarts the service to apply the changes.

        :param service_name: The name of the DHCP service (e.g. ``dhcpd`` or ``isc-dhcp-server`` on Debian/Ubuntu).
        :param version: The IP version to restart the DHCP service for, either ``4`` or ``6``. For ``6``, the
                         service name passed to the process management module has the version appended (e.g.
                         ``dhcpd6``).
        :return: ``0`` on success. ``-1`` if the ``dhcpd`` executable could not be found; any other non-zero
                 value is the return code of the service restart itself. (A failed config test, ``-t -q``, is
                 logged but does not prevent or get returned as the restart attempt's result.)
        """
        # The ISC DHCP daemon binary is called "dhcpd" on all distros, even on Debian/Ubuntu where the service
        # itself is named "isc-dhcp-server".
        dhcpd_path = shutil.which("dhcpd")
        if dhcpd_path is None:
            self.logger.error("dhcpd path could not be found")
            return -1
        return_code_service_restart = utils.subprocess_call(
            [dhcpd_path, f"-{version}", "-t", "-q"], shell=False
        )
        if return_code_service_restart != 0:
            self.logger.error("Testing config - %s -t failed", service_name)
        process_management_module = self.api.get_process_management_module()
        if version == 4:
            return_code_service_restart = process_management_module.restart_service(
                self.api, service_name
            )
        else:
            return_code_service_restart = process_management_module.restart_service(
                self.api, f"{service_name}{version}"
            )
        if return_code_service_restart != 0:
            self.logger.error("%s service failed", service_name)
        return return_code_service_restart

    def write_configs(self) -> None:
        """
        DHCP files are written when ``manage_dhcp`` is set in our settings.

        :raises OSError: Raised if a rendered config file could not be written.
        :raises ValueError: Raised if no DHCP template could be found.
        """
        self.generic_entry_cnt = 0
        self.config = self.gen_full_config()
        self._write_configs(self.config)

    def _write_configs(self, data: Optional[Dict[Any, Any]] = None) -> None:
        """
        Write the IPv4 and/or IPv6 DHCP config files, depending on ``manage_dhcp_v4``/``manage_dhcp_v6``.

        :param data: The full DHCP config data, shared between the v4 and v6 templates.
        :raises ValueError: Raised if ``data`` is empty.
        """
        if not data:
            raise ValueError("No config to write.")

        if self.settings.manage_dhcp_v4:
            self.write_v4_config(data)
        if self.settings.manage_dhcp_v6:
            self.write_v6_config(data)

    def restart_service(self) -> int:
        """
        Restart whichever of the IPv4/IPv6 DHCP services are enabled via ``manage_dhcp_v4``/``manage_dhcp_v6``. A
        no-op (returning ``0``) if ``restart_dhcp`` is disabled in the settings.

        :return: ``0`` on success. If restarting fails for v4, v6, or both, the (bitwise-OR'd) non-zero return
                 codes of the individual :meth:`restart_dhcp` calls.
        """
        if not self.settings.restart_dhcp:
            return 0

        # Even if one fails, try both and return an error
        ret = 0
        service = utils.dhcp_service_name()
        if self.settings.manage_dhcp_v4:
            ret |= self.restart_dhcp(service, 4)
        if self.settings.manage_dhcp_v6:
            ret |= self.restart_dhcp(service, 6)
        return ret


def get_manager(api: "CobblerAPI") -> _IscManager:
    """
    Creates a manager object to manage an isc dhcp server.

    :param api: The API which holds all information in the current Cobbler instance.
    :return: The object to manage the server with.
    """
    # Singleton used, therefore ignoring 'global'
    global MANAGER  # pylint: disable=global-statement

    if not MANAGER:
        MANAGER = _IscManager(api)  # type: ignore
    return MANAGER
