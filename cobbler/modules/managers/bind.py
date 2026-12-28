"""
This is some of the code behind 'cobbler sync': it manages an ISC BIND nameserver by rendering ``named.conf``,
``secondary.conf`` and the forward/reverse zone files from templates, based on the systems Cobbler knows about.
"""

# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2006-2009, Red Hat, Inc and Others
# SPDX-FileCopyrightText: Michael DeHaan <michael.dehaan AT gmail>
# SPDX-FileCopyrightText: John Eckersberg <jeckersb@redhat.com>

import ipaddress
import pathlib
import re
import time
from typing import TYPE_CHECKING, Dict, Iterable, List, Optional, Tuple, Union

from cobbler import enums, utils
from cobbler.modules.managers import DnsManagerModule

if TYPE_CHECKING:
    from cobbler.api import CobblerAPI
    from cobbler.items.template import Template


MANAGER = None


def register() -> str:
    """
    The mandatory Cobbler module registration hook.

    :return: Always "manage".
    """
    return "manage"


class MetadataZoneHelper:
    """
    Helper class to hold data for template rendering of named config files.
    """

    def __init__(
        self,
        forward_zones: List[str],
        reverse_zones: List[Tuple[str, str]],
        zone_include: str,
    ):
        """
        Constructor.

        :param forward_zones: The names of all configured forward zones.
        :param reverse_zones: The configured reverse zones as ``(zone, in-addr.arpa/ip6.arpa name)`` pairs.
        :param zone_include: The rendered ``zone { ... };`` blocks to embed in the template, one per (forward or
                              reverse) zone.
        """
        self.forward_zones: List[str] = forward_zones
        self.reverse_zones: List[Tuple[str, str]] = reverse_zones
        self.zone_include = zone_include
        self.bind_master = ""
        self.bind_zonefiles = ""


class _BindManager(DnsManagerModule):
    """
    Manages an ISC BIND nameserver by writing ``named.conf``, ``secondary.conf`` and zone files rendered from
    templates and restarting the ``named``/``bind`` service.
    """

    @staticmethod
    def what() -> str:
        """
        Identifies what this class is managing.

        :return: Always will return ``bind``.
        """
        return "bind"

    def __init__(self, api: "CobblerAPI"):
        """
        Constructor.

        :param api: The API instance to resolve all information with.
        """
        super().__init__(api)

        self.settings_file = utils.namedconf_location()
        self.zonefile_base = self.settings.bind_zonefile_path + "/"

    def regen_hosts(self) -> None:
        """
        No-op for BIND. ``DnsManagerModule`` requires this method so ``cobbler sync`` can call it unconditionally,
        but BIND has no separate hosts-file step: :meth:`write_configs` already (re)renders the zone files - which
        serve the same purpose here as a hosts file does for dnsmasq/ndjbdns - from the current system list on
        every sync.
        """

    def __find_named_template(self, tag: str, error_message: str) -> "Template":
        """
        Find the active (falling back to default) template for the given tag.

        Mirrors isc.py's "prefer active over default" tie-breaking
        (cobbler/modules/managers/isc.py's ``_write_config()``) - a plain
        ``find_template(False, ...)`` has no such preference: it just returns whichever
        collection-insertion-order match happens to come first, which is always the
        read-only built-in template rather than any custom, "active"-tagged one an admin
        registers alongside it.

        :param tag: The ``TemplateTag`` value to search for.
        :param error_message: Error to raise if neither an active nor a default template
                               is found.
        """
        search_result = self.api.find_template(True, False, tags=tag)
        if search_result is None or not isinstance(search_result, list):
            raise TypeError("Search result for named template must be of type list!")
        named_template: Optional["Template"] = None
        for template in search_result:
            if enums.TemplateTag.ACTIVE.value in template.tags:
                named_template = template
                break
            if enums.TemplateTag.DEFAULT.value in template.tags:
                named_template = template
        if named_template is None:
            raise ValueError(error_message)
        return named_template

    @staticmethod
    def __expand_ipv6(address: str) -> str:
        """
        Expands an IPv6 address to long format i.e. ``xxxx:xxxx:xxxx:xxxx:xxxx:xxxx:xxxx:xxxx``

        This function was created by Chris Miller, approved for GLP use, taken verbatim from:
        https://forrst.com/posts/Python_Expand_Abbreviated_IPv6_Addresses-1kQ

        :param address: Shortened IPv6 address.
        :return: The full IPv6 address.
        """
        full_address = ""  # All groups
        expanded_address = ""  # Each group padded with leading zeroes
        valid_group_count = 8
        valid_group_size = 4
        if "::" not in address:  # All groups are already present
            full_address = address
        else:  # Consecutive groups of zeroes have been collapsed with "::"
            sides = address.split("::")
            groups_present = 0
            for side in sides:
                if len(side) > 0:
                    groups_present += len(side.split(":"))
            if len(sides[0]) > 0:
                full_address += sides[0] + ":"
            for _ in range(0, valid_group_count - groups_present):
                full_address += "0000:"
            if len(sides[1]) > 0:
                full_address += sides[1]
            if full_address[-1] == ":":
                full_address = full_address[:-1]
        groups = full_address.split(":")
        for group in groups:
            while len(group) < valid_group_size:
                group = "0" + group
            expanded_address += group + ":"
        if expanded_address[-1] == ":":
            expanded_address = expanded_address[:-1]
        return expanded_address

    @staticmethod
    def __match_zone(host: str, zones: Iterable[str]) -> str:
        """
        Find the longest configured zone whose suffix matches ``host``.

        E.g. if you have a host a.b.c.d.e and ``zones`` contains both c.d.e and b.c.d.e,
        then a.b.c.d.e should match b.c.d.e (the more specific zone).

        :param host: The fully qualified DNS name to match.
        :param zones: The configured zone names to match against.
        :return: The longest matching zone, or an empty string if none match.
        """
        best_match = ""
        for zone in zones:
            if re.search(rf"\.{zone}$", host) and len(zone) > len(best_match):
                best_match = zone
        return best_match

    def __forward_zones(self) -> Dict[str, Dict[str, List[str]]]:
        """
        Returns a map of zones and the records that belong in them
        """
        zones: Dict[str, Dict[str, List[str]]] = {}
        forward_zones = self.settings.manage_forward_zones
        if not isinstance(forward_zones, list):  # type: ignore
            # Gracefully handle when user inputs only a single zone as a string instead of a list with only a single
            # item
            forward_zones = [forward_zones]

        for zone in forward_zones:
            zones[zone] = {}

        for system in self.systems:
            # Use list() to avoid "dictionary changed size during iteration"
            for _, interface in list(system.interfaces.items()):
                host: str = interface.dns.name
                ipv4: str = interface.ipv4.address
                ipv6: str = interface.ipv6.address
                ipv6_sec_addrs: List[str] = interface.ipv6.secondaries
                if not system.is_management_supported(cidr_ok=False):
                    continue
                if not host:
                    # gotsta have some dns_name and ip or else!
                    continue
                if host.find(".") == -1:
                    continue

                best_match = self.__match_zone(host, zones)

                # no match
                if best_match == "":
                    continue

                # strip the zone off the dns_name
                host = re.sub(rf"\.{best_match}$", "", host)

                # if we are to manage ipmi hosts, add that too
                if self.settings.bind_manage_ipmi:
                    if system.power.address != "":
                        power_address_is_ip = False
                        power_address = ""
                        # see if the power address is an IPv4 or IPv6 address. "ipaddress" is strict, in contrast to
                        # "socket.inet_aton" which also accepts trailing garbage or integer/hex notations. The
                        # normalized address is written to the zone, never the raw string. The record type (A or AAAA)
                        # follows from the address when the zone is written.
                        try:
                            ipmi_ip = ipaddress.ip_address(system.power.address)
                            power_address = str(ipmi_ip)
                            # A scoped IPv6 address ("fe80::1%eth0") is parsed, but it is not valid in a zone file.
                            power_address_is_ip = (
                                getattr(ipmi_ip, "scope_id", None) is None
                            )
                        except ValueError:
                            power_address_is_ip = False

                        # if the power address is an IP, then add it to the DNS with the host suffix of "-ipmi"
                        # TODO: Perhpas the suffix can be configurable through settings?
                        if power_address_is_ip:
                            ipmi_host = host + "-ipmi"
                            ipmi_ips: List[str] = [power_address]
                            try:
                                zones[best_match][ipmi_host] = (
                                    ipmi_ips + zones[best_match][ipmi_host]
                                )
                            except KeyError:
                                zones[best_match][ipmi_host] = ipmi_ips

                # Create a list of IP addresses for this host
                ips: List[str] = []
                if ipv4:
                    ips.append(ipv4)

                if ipv6:
                    ips.append(ipv6)

                if ipv6_sec_addrs:
                    ips += ipv6_sec_addrs

                if ips:
                    try:
                        zones[best_match][host] = ips + zones[best_match][host]
                    except KeyError:
                        zones[best_match][host] = ips

        return zones

    def __reverse_zones(self) -> Dict[str, Dict[str, Union[str, List[str]]]]:
        """
        Returns a map of zones and the records that belong in them

        :return: A dict with all zones.
        """
        zones: Dict[str, Dict[str, Union[str, List[str]]]] = {}
        reverse_zones = self.settings.manage_reverse_zones
        if not isinstance(reverse_zones, list):  # type: ignore
            # Gracefully handle when user inputs only a single zone as a string instead of a list with only a single
            # item
            reverse_zones = [reverse_zones]

        for zone in reverse_zones:
            # expand and IPv6 zones
            if ":" in zone:
                zone = (self.__expand_ipv6(zone + "::1"))[:19]
            zones[zone] = {}

        for system in self.systems:
            # Use list() to avoid "dictionary changed size during iteration"
            for _, interface in list(system.interfaces.items()):
                host = interface.dns.name
                ip_address = interface.ipv4.address
                ipv6 = interface.ipv6.address
                ipv6_sec_addrs = interface.ipv6.secondaries
                if not system.is_management_supported(cidr_ok=False):
                    continue
                if not host or ((not ip_address) and (not ipv6)):
                    # gotta have some dns_name and ip or else!
                    continue

                if ip_address:
                    # Match the longest zone! E.g. if you have an ip 1.2.3.4
                    # if manage_reverse_zones has:
                    # - 1.2
                    # - 1.2.3
                    # then 1.2.3.4 should go in 1.2.3
                    best_match = ""
                    for zone in zones:
                        if re.search(rf"^{zone}\.", ip_address) and len(zone) > len(
                            best_match
                        ):
                            best_match = zone

                    if best_match != "":
                        # strip the zone off the front of the ip reverse the rest of the octets append the remainder
                        # + dns_name
                        ip_address = ip_address.replace(best_match, "", 1)
                        if ip_address[0] == ".":  # strip leading '.' if it's there
                            ip_address = ip_address[1:]
                        zones[best_match][ip_address] = host + "."

                if ipv6 or ipv6_sec_addrs:
                    ip6s: List[str] = []
                    if ipv6:
                        ip6s.append(ipv6)
                    for each_ipv6 in ip6s + ipv6_sec_addrs:
                        # convert the IPv6 address to long format
                        long_ipv6 = self.__expand_ipv6(each_ipv6)
                        # All IPv6 zones are forced to have the format xxxx:xxxx:xxxx:xxxx
                        zone = long_ipv6[:19]
                        if zone not in zones:
                            # no reverse zone is configured for this network
                            continue
                        ipv6_host_part = long_ipv6[20:]
                        zones[zone][ipv6_host_part] = host + "."

        return zones

    def __write_named_conf(self) -> None:
        """
        Write out the named.conf main config file from the template.

        :raises OSError: Raised if the rendered config file could not be written.
        """
        settings_file = self.settings.bind_chroot_path + self.settings_file

        metadata = MetadataZoneHelper(list(self.__forward_zones().keys()), [], "")
        metadata.bind_zonefiles = self.settings.bind_zonefile_path

        for zone in metadata.forward_zones:
            txt = f"""
zone "{zone}." {{
    type master;
    file "{zone}";
}};
"""
            metadata.zone_include = metadata.zone_include + txt

        for zone in self.__reverse_zones():
            # IPv6 zones are : delimited
            if ":" in zone:
                # if IPv6, assume xxxx:xxxx:xxxx:xxxx
                #                 0123456789012345678
                long_zone = (self.__expand_ipv6(zone + "::1"))[:19]
                tokens = list(re.sub(":", "", long_zone))
                tokens.reverse()
                arpa = ".".join(tokens) + ".ip6.arpa"
            else:
                # IPv4 address split by '.'
                tokens = zone.split(".")
                tokens.reverse()
                arpa = ".".join(tokens) + ".in-addr.arpa"
                #
            metadata.reverse_zones.append((zone, arpa))
            txt = f"""
zone "{arpa}." {{
    type master;
    file "{zone}";
}};
"""
            metadata.zone_include = metadata.zone_include + txt

        search_result = self.__find_named_template(
            enums.TemplateTag.NAMED_PRIMARY.value,
            "Could not location primary named template.",
        )

        self.logger.info("generating %s", settings_file)
        self.api.templar.render(search_result.content, metadata.__dict__, settings_file)

    def __write_secondary_conf(self) -> None:
        """
        Write out the secondary.conf secondary config file from the template.
        """
        settings_file = self.settings.bind_chroot_path + "/etc/secondary.conf"

        metadata = MetadataZoneHelper(list(self.__forward_zones().keys()), [], "")
        metadata.bind_zonefiles = self.settings.bind_zonefile_path

        for zone in metadata.forward_zones:
            txt = f"""
zone "{zone}." {{
    type slave;
    masters {{
        {self.settings.bind_master};
    }};
    file "data/{zone}";
}};
"""
            metadata.zone_include = metadata.zone_include + txt

        for zone in self.__reverse_zones():
            # IPv6 zones are : delimited
            if ":" in zone:
                # if IPv6, assume xxxx:xxxx:xxxx:xxxx for the zone
                #                 0123456789012345678
                long_zone = (self.__expand_ipv6(zone + "::1"))[:19]
                tokens = list(re.sub(":", "", long_zone))
                tokens.reverse()
                arpa = ".".join(tokens) + ".ip6.arpa"
            else:
                # IPv4 zones split by '.'
                tokens = zone.split(".")
                tokens.reverse()
                arpa = ".".join(tokens) + ".in-addr.arpa"
                #
            metadata.reverse_zones.append((zone, arpa))
            txt = f"""
zone "{arpa}." {{
    type slave;
    masters {{
        {self.settings.bind_master};
    }};
    file "data/{zone}";
}};
"""
            metadata.zone_include = metadata.zone_include + txt
            metadata.bind_master = self.settings.bind_master

        search_result = self.__find_named_template(
            enums.TemplateTag.NAMED_SECONDARY.value,
            "Could not location secondary named template.",
        )

        self.logger.info("generating %s", settings_file)
        self.api.templar.render(search_result.content, metadata.__dict__, settings_file)

    def __ip_sort(self, ips: Iterable[str]) -> List[str]:
        """
        Sorts IP addresses (or partial addresses) in a numerical fashion per-octet or quartet

        :param ips: A list of all IP addresses (v6 and v4 mixed possible) which shall be sorted.
        :return: The list with sorted IP addresses.
        """
        quartets: List[List[int]] = []
        octets: List[List[int]] = []
        for each_ip in ips:
            # IPv6 addresses are ':' delimited
            if ":" in each_ip:
                # IPv6
                # strings to integer quartet chunks so we can sort numerically
                quartets.append([int(i, 16) for i in each_ip.split(":")])
            else:
                # IPv4
                # strings to integer octet chunks so we can sort numerically
                octets.append([int(i) for i in each_ip.split(".")])

        quartets.sort()
        octets.sort()

        # integers back to four character hex strings
        quartets_str = [[format(i, "04x") for i in x] for x in quartets]
        # integers back to strings
        octets_str = [[str(i) for i in x] for x in octets]
        return [".".join(i) for i in octets_str] + [":".join(i) for i in quartets_str]

    def __pretty_print_host_records(
        self,
        hosts: Union[Dict[str, Union[str, List[str]]], Dict[str, List[str]]],
        rectype: str = "A",
        rclass: str = "IN",
    ) -> str:
        """
        Format host records by order and with consistent indentation

        :param hosts: The hosts to pretty print.
        :param rectype: The record type.
        :param rclass: The record class.
        :return: A string with all pretty printed hosts.
        """

        # Warns on hosts without dns_name, need to iterate over system to name the
        # particular system

        for system in self.systems:
            # Use list() to avoid "dictionary changed size during iteration"
            for name, interface in list(system.interfaces.items()):
                if interface.dns.name == "":
                    self.logger.info(
                        "Warning: dns_name unspecified in the system: %s, while writing host records",
                        system.name,
                    )

        if not len(hosts):
            return ""  # zones with no hosts

        if rectype == "PTR":

            def translate_ip(ip: str) -> str:
                if ":" in ip:
                    tokens = list(re.sub(":", "", ip))
                else:
                    tokens = ip.split(".")
                tokens.reverse()
                return ".".join(tokens)

            names = self.__ip_sort(hosts.keys())
            hosts = dict(map(lambda ip: (translate_ip(ip), hosts[ip]), names))
            names = list(map(translate_ip, names))
        else:
            names = sorted(hosts.keys())

        max_name = max([len(i) for i in names])

        result = ""
        for name in names:
            spacing = " " * (max_name - len(name))
            my_name = f"{name}{spacing}"
            my_host_record = hosts[name]
            if isinstance(my_host_record, str):
                my_host_list = [my_host_record]
            else:
                my_host_list = my_host_record
            for my_host in my_host_list:
                my_rectype = rectype[:]
                if rectype == "A":
                    if ":" in my_host:
                        my_rectype = "AAAA"
                    else:
                        my_rectype = "A   "
                result += f"{my_name}  {rclass}  {my_rectype}  {my_host};\n"
        return result

    def __cname_records(
        self, forward_zones: Dict[str, Dict[str, List[str]]]
    ) -> Dict[str, str]:
        """
        Format CNAMEs with consistent indentation, grouped by the forward zone they
        belong to (determined the same way as the A/AAAA records in
        :meth:`__forward_zones`), so a CNAME is only ever written into the single zone
        file matching its ``dns_name`` instead of into every configured zone.

        :param forward_zones: The zones returned by :meth:`__forward_zones`.
        :return: A map of zone name to its pretty printed cname records.
        """
        result: Dict[str, str] = {zone: "" for zone in forward_zones}

        # This loop warns and skips the host without dns_name instead of outright exiting
        # Which results in empty records without any warning to the users

        for system in self.systems:
            # Use list() to avoid "dictionary changed size during iteration"
            for _, interface in list(system.interfaces.items()):
                cnames = interface.dns.common_names
                if not cnames:
                    continue

                try:
                    if interface.dns.name != "":
                        zone = self.__match_zone(interface.dns.name, forward_zones)
                        if zone == "":
                            continue
                        dnsname = interface.dns.name.split(".")[0]
                        for cname in cnames:
                            result[
                                zone
                            ] += f"{cname.split('.')[0]}  CNAME  {dnsname};\n"
                    else:
                        self.logger.warning(
                            'CNAME generation for system "%s" was skipped due to a missing dns_name entry while writing'
                            "records!",
                            system.name,
                        )
                        continue
                except Exception as exception:
                    self.logger.exception(
                        "Unspecified error during creation of CNAME for bind9 records!",
                        exc_info=exception,
                    )

        return result

    def __write_zone_files(self) -> None:
        """
        Write out the forward and reverse zone files for all configured zones
        """
        cobbler_server = self.settings.server
        # this could be a config option too
        serial_filename = pathlib.Path("/var/lib/cobbler/bind_serial")
        # need a counter for new bind format
        serial = time.strftime("%Y%m%d00")
        if serial_filename.exists():
            old_serial = serial_filename.read_text(encoding="UTF-8")
            # same date
            if serial[0:8] == old_serial[0:8]:
                if int(old_serial[8:10]) < 99:
                    serial = f"{serial[0:8]}{(int(old_serial[8:10]) + 1):02}"
        serial_filename.write_text(serial, encoding="UTF-8")

        forward = self.__forward_zones()
        reverse = self.__reverse_zones()
        cname_records = self.__cname_records(forward)

        search_result = self.__find_named_template(
            enums.TemplateTag.NAMED_ZONE_DEFAULT.value,
            "Could not locate default zone named template.",
        )

        zonefileprefix = self.settings.bind_chroot_path + self.zonefile_base

        for zone, hosts in forward.items():
            metadata = {
                "cobbler_server": cobbler_server,
                "serial": serial,
                "zonename": zone,
                "zonetype": "forward",
                "cname_record": "",
                "host_record": "",
            }

            if ":" in zone:
                long_zone = (self.__expand_ipv6(zone + "::1"))[:19]
                tokens = list(re.sub(":", "", long_zone))
                tokens.reverse()
                zone_origin = ".".join(tokens) + ".ip6.arpa."
            else:
                zone_origin = ""
            # grab zone-specific template if it exists
            search_result_zone = self.api.find_template(
                True, False, tags=enums.TemplateTag.NAMED_ZONE_SPECIFC.value
            )
            if search_result_zone is None or not isinstance(search_result_zone, list):
                raise ValueError("Could not locate primary named template.")
            found_zone_specific_template = False
            for result in search_result_zone:
                if zone in result.tags:
                    found_zone_specific_template = True
                    # If this is an IPv6 zone, set the origin to the zone for this template
                    if zone_origin:
                        template_data = (
                            r"\$ORIGIN " + zone_origin + "\n" + result.content
                        )
                    else:
                        template_data = result.content
            if not found_zone_specific_template:
                # If this is an IPv6 zone, set the origin to the zone for this template
                if zone_origin:
                    template_data = (
                        r"\$ORIGIN " + zone_origin + "\n" + search_result.content
                    )
                else:
                    template_data = search_result.content

            metadata["cname_record"] = cname_records[zone]
            metadata["host_record"] = self.__pretty_print_host_records(hosts)

            zonefilename = zonefileprefix + zone
            self.logger.info("generating (forward) %s", zonefilename)
            # pylint: disable-next=possibly-used-before-assignment
            self.api.templar.render(template_data, metadata, zonefilename)  # type: ignore

        for zone, hosts in reverse.items():
            metadata = {
                "cobbler_server": cobbler_server,
                "serial": serial,
                "zonename": zone,
                "zonetype": "reverse",
                "cname_record": "",
                "host_record": "",
            }

            # grab zone-specific template if it exists
            search_result_zone = self.api.find_template(
                True, False, tags=enums.TemplateTag.NAMED_ZONE_SPECIFC.value
            )
            if search_result_zone is None or not isinstance(search_result_zone, list):
                raise ValueError("Could not locate primary named template.")
            found_zone_specific_template = False
            for result in search_result_zone:
                if zone in result.tags:
                    found_zone_specific_template = True
                    template_data = result.content
            if not found_zone_specific_template:
                template_data = search_result.content

            # CNAMEs are forward-zone (domain name) records; reverse/PTR zones are
            # indexed by IP address and cannot meaningfully contain them.
            metadata["host_record"] = self.__pretty_print_host_records(
                hosts, rectype="PTR"
            )

            zonefilename = zonefileprefix + zone
            self.logger.info("generating (reverse) %s", zonefilename)
            self.api.templar.render(template_data, metadata, zonefilename)  # type: ignore

    def write_configs(self) -> None:
        """
        BIND files are written when ``manage_dns`` is set in our settings.
        """

        self.__write_named_conf()
        self.__write_secondary_conf()
        self.__write_zone_files()

    def restart_service(self) -> int:
        """
        Restarts the ``named``/``bind`` service so it picks up the newly written config files.
        """
        named_service_name = utils.named_service_name()
        return self.api.get_process_management_module().restart_service(
            self.api, named_service_name
        )


def get_manager(api: "CobblerAPI") -> "_BindManager":
    """
    This returns the object to manage a BIND server located locally on the Cobbler server.

    :param api: The API to resolve all information with.
    :return: The BindManger object to manage bind with.
    """
    # Singleton used, therefore ignoring 'global'
    global MANAGER  # pylint: disable=global-statement

    if not MANAGER:
        MANAGER = _BindManager(api)  # type: ignore
    return MANAGER
