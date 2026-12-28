"""
Test to verify the functionallity of the isc bind module.
"""

import time
from fnmatch import fnmatch
from typing import TYPE_CHECKING, Any, Callable, Dict, List, TextIO, Tuple

import pytest

from cobbler.api import CobblerAPI
from cobbler.items import distro, profile
from cobbler.modules.managers import bind

if TYPE_CHECKING:
    from pytest import TempPathFactory
    from pytest_mock import MockerFixture


def _get_file_and_mode(
    file: Any, mode: str = "r", *args: Any, **kwargs: Any
) -> Tuple[Any, str]:
    """
    Helper to extract the file and mode arguments from a call to open(),
    Because it is an actual callable function, it can handle the exact
    same combinations of positional and keyword arguments as open().
    """
    return file, mode


class MockFiles:
    """
    Implements a mock filesystem using MockerFixture.
    """

    def __init__(self, mocker: "MockerFixture", files: Dict[str, str]):
        self.mocker = mocker
        self.files = files
        self.real_patterns: List[str] = list()
        self.open_unknown = mocker.mock_open()
        self._real_open = open
        self.patch = mocker.patch("builtins.open", self.open)

    def _is_real(self, path: str) -> bool:
        for pat in self.real_patterns:
            if fnmatch(path, pat):
                return True
        return False

    def open(self, *args: Any, **kwargs: Any) -> TextIO:
        """
        Open a mock file.
        """
        # We know what arguments are passed to open by the tests but the type checker has no way of knowing.
        path, mode = _get_file_and_mode(*args, **kwargs)
        if "r" not in mode:
            return self._real_open(*args, **kwargs)  # type: ignore[reportUnknownVariableType]
        open_data = self.files.get(path, self.open_unknown)
        if isinstance(open_data, str):
            open_data = self.mocker.mock_open(read_data=open_data)
            self.files[path] = open_data
        elif open_data == self.open_unknown and self._is_real(path):
            return self._real_open(*args, **kwargs)  # type: ignore[reportUnknownVariableType]
        return open_data(*args, **kwargs)  # type: ignore[reportOptionalCall]


@pytest.fixture(scope="function")
def mock_config_files(
    mocker: "MockerFixture",
    tmp_path_factory: "TempPathFactory",
) -> MockFiles:
    """
    Provide BIND config files for testing.
    """

    files = {
        "/etc/cobbler/named.template": """options {
          listen-on port 53 { 127.0.0.1; };
          directory       "@@bind_zonefiles@@";
          dump-file       "@@bind_zonefiles@@/data/cache_dump.db";
          statistics-file "@@bind_zonefiles@@/data/named_stats.txt";
          memstatistics-file "@@bind_zonefiles@@/data/named_mem_stats.txt";
          allow-query     { localhost; };
          recursion yes;
};

#for $zone in $forward_zones
zone "${zone}." {
    type master;
    file "$zone";
};

#end for
#for $zone, $arpa in $reverse_zones
zone "${arpa}." {
    type master;
    file "$zone";
};

#end for
""",
        "/etc/cobbler/secondary.template": "garbage",
        "/etc/cobbler/zone.template": """\\$TTL 3600
@                       IN      SOA     $cobbler_server. nobody.example.com. (
                                        $serial      ; Serial
                                        86400        ; Refresh (1 day)
                                        7200         ; Retry   (2 hours)
                                        604800       ; Expire  (1 week)
                                        3600         ; TTL     (1 hour)
                                        )

@                       IN      NS      $cobbler_server.

;; CNAMEs
$cname_record

;; Hosts
$host_record
""",
    }
    mock_files = MockFiles(mocker, files)
    mock_files.real_patterns.extend(
        (
            "/code/*",
            "/etc/cobbler/*",
            "/etc/mtab",
            "/var/lib/cobbler/*",
            str(tmp_path_factory.getbasetemp().joinpath("*")),
        )
    )
    return mock_files


def assert_zone_has(path: str, *expect: List[str]) -> None:
    """
    Test that a zone file contains the expected tokens in the given order.
    """
    parsed = list(
        map(lambda line: line[: line.find(";")].split(), open(path).readlines())
    )
    it = iter(parsed)
    for line in expect:
        while True:
            try:
                actual = next(it)
            except StopIteration:
                if line in parsed:
                    raise AssertionError(f"{line} misplaced in {parsed}")
                else:
                    raise AssertionError(f"{line} not found in {parsed}")
            if line == actual:
                break


@pytest.fixture(scope="function", autouse=True)
def reset_singleton():
    """
    Helper fixture to reset the isc singleton before and after a test.
    """
    bind.MANAGER = None
    yield
    bind.MANAGER = None


def test_register():
    """
    Test if the manager registers with the correct ID.
    """
    # Arrange & Act
    result = bind.register()

    # Assert
    assert result == "manage"


def test_manager_what():
    """
    Test if the manager identifies itself correctly.
    """
    # pylint: disable=protected-access
    # Arrange & Act & Assert
    assert bind._BindManager.what() == "bind"  # type: ignore


def test_get_manager(cobbler_api: CobblerAPI):
    """
    Test if the singleton is correctly initialized.
    """
    # pylint: disable=protected-access
    # Arrange & Act
    result = bind.get_manager(cobbler_api)

    # Assert
    isinstance(result, bind._BindManager)  # type: ignore


def test_write_configs(
    mocker: "MockerFixture",
    cobbler_api: CobblerAPI,
    mock_config_files: MockFiles,
    create_distro: Callable[[], distro.Distro],
    create_profile: Callable[[str], profile.Profile],
):
    """
    Test if the manager is able to correctly write the configuration files.
    """
    # Arrange
    settings = cobbler_api.settings()
    settings.from_dict(
        {
            "server": "cobbler.example.com",
            "manage_dns": True,
            "manage_forward_zones": ["example.com"],
            "manage_reverse_zones": ["192.168.1", "2001:db8:0:1"],
            "manage_dhcp_v4": False,
            "manage_dhcp_v6": False,
        }
    )

    test_distro = create_distro()
    test_profile = create_profile(test_distro.uid)
    test_system = cobbler_api.new_system(name="test", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.2"},
        ipv6={"address": "2001:db8:0:1::2"},
        dns={"name": "test.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="secondary",
        ipv4={"address": "192.168.1.123"},
        ipv6={"address": "2001:db8:0:1::abcd"},
        dns={"name": "second.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    mocker.stopall()

    assert open("/var/lib/cobbler/bind_serial").read() == time.strftime("%Y%m%d00")

    assert_zone_has(
        "/var/lib/named/example.com",
        ["@", "IN", "SOA", "cobbler.example.com.", "nobody.example.com.", "("],
        ["IN", "NS", "cobbler.example.com."],
        ["second", "IN", "A", "192.168.1.123"],
        ["second", "IN", "AAAA", "2001:db8:0:1::abcd"],
        ["test", "IN", "A", "192.168.1.2"],
        ["test", "IN", "AAAA", "2001:db8:0:1::2"],
    )
    assert_zone_has(
        "/var/lib/named/192.168.1",
        ["@", "IN", "SOA", "cobbler.example.com.", "nobody.example.com.", "("],
        ["IN", "NS", "cobbler.example.com."],
        ["2", "IN", "PTR", "test.example.com."],
        ["123", "IN", "PTR", "second.example.com."],
    )
    assert_zone_has(
        "/var/lib/named/2001:0db8:0000:0001",
        ["@", "IN", "SOA", "cobbler.example.com.", "nobody.example.com.", "("],
        ["IN", "NS", "cobbler.example.com."],
        ["2.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "test.example.com."],
        ["d.c.b.a.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "second.example.com."],
    )

    mock_config_files.open_unknown.assert_not_called()


def test_write_configs_ipv6_without_reverse_zone(
    mocker: "MockerFixture",
    cobbler_api: CobblerAPI,
    mock_config_files: MockFiles,
    create_distro: Callable[[], distro.Distro],
    create_profile: Callable[[str], profile.Profile],
):
    """
    Test that an IPv6 address outside of the configured reverse zones is only left out of the reverse zones.
    """
    # Arrange
    settings = cobbler_api.settings()
    settings.from_dict(
        {
            "server": "cobbler.example.com",
            "manage_dns": True,
            "manage_forward_zones": ["example.com"],
            "manage_reverse_zones": ["192.168.1", "2001:db8:0:1"],
            "manage_dhcp_v4": False,
            "manage_dhcp_v6": False,
        }
    )

    test_distro = create_distro()
    test_profile = create_profile(test_distro.uid)
    test_system = cobbler_api.new_system(name="test", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.2"},
        ipv6={
            "address": "2001:db8:0:2::2",
            "secondaries": ["2001:db8:0:1::3"],
        },
        dns={"name": "test.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    mocker.stopall()

    assert_zone_has(
        "/var/lib/named/example.com",
        ["test", "IN", "A", "192.168.1.2"],
        ["test", "IN", "AAAA", "2001:db8:0:2::2"],
        ["test", "IN", "AAAA", "2001:db8:0:1::3"],
    )
    assert_zone_has(
        "/var/lib/named/192.168.1",
        ["2", "IN", "PTR", "test.example.com."],
    )
    assert_zone_has(
        "/var/lib/named/2001:0db8:0000:0001",
        ["3.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "test.example.com."],
    )


def test_sort_zones(
    mocker: "MockerFixture",
    cobbler_api: CobblerAPI,
    mock_config_files: MockFiles,
    create_distro: Callable[[], distro.Distro],
    create_profile: Callable[[str], profile.Profile],
):
    """
    Test if the RRs in a zone file are correctly sorted.
    """
    # Arrange
    settings = cobbler_api.settings()
    settings.from_dict(
        {
            "server": "cobbler.example.com",
            "manage_dns": True,
            "manage_forward_zones": ["example.com"],
            "manage_reverse_zones": ["192.168", "2001:db8:0:1"],
            "manage_dhcp_v4": False,
            "manage_dhcp_v6": False,
        }
    )

    test_distro = create_distro()
    test_profile = create_profile(test_distro.uid)

    test_system = cobbler_api.new_system(name="alpha", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.2.1"},
        ipv6={"address": "2001:db8:0:1::21"},
        dns={"name": "alpha.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    test_system = cobbler_api.new_system(name="beta", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.1"},
        ipv6={"address": "2001:db8:0:1::11"},
        dns={"name": "beta.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    test_system = cobbler_api.new_system(name="gamma", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.2"},
        ipv6={"address": "2001:db8:0:1::12"},
        dns={"name": "gamma.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    mocker.stopall()

    assert_zone_has(
        "/var/lib/named/example.com",
        ["alpha", "IN", "A", "192.168.2.1"],
        ["alpha", "IN", "AAAA", "2001:db8:0:1::21"],
        ["beta", "IN", "A", "192.168.1.1"],
        ["beta", "IN", "AAAA", "2001:db8:0:1::11"],
        ["gamma", "IN", "A", "192.168.1.2"],
        ["gamma", "IN", "AAAA", "2001:db8:0:1::12"],
    )
    assert_zone_has(
        "/var/lib/named/192.168",
        ["1.1", "IN", "PTR", "beta.example.com."],
        ["2.1", "IN", "PTR", "gamma.example.com."],
        ["1.2", "IN", "PTR", "alpha.example.com."],
    )
    assert_zone_has(
        "/var/lib/named/2001:0db8:0000:0001",
        ["1.1.0.0.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "beta.example.com."],
        ["2.1.0.0.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "gamma.example.com."],
        ["1.2.0.0.0.0.0.0.0.0.0.0.0.0.0.0", "IN", "PTR", "alpha.example.com."],
    )

    mock_config_files.open_unknown.assert_not_called()


def test_cname_records_scoped_to_matching_forward_zone(
    mocker: "MockerFixture",
    cobbler_api: CobblerAPI,
    mock_config_files: MockFiles,
    create_distro: Callable[[], distro.Distro],
    create_profile: Callable[[str], profile.Profile],
):
    """
    Test that a CNAME is only written into the forward zone file matching its dns_name,
    instead of being duplicated into every configured forward (and reverse) zone file.
    """
    # Arrange
    settings = cobbler_api.settings()
    settings.from_dict(
        {
            "server": "cobbler.example.com",
            "manage_dns": True,
            "manage_forward_zones": ["zone1.example.com", "zone2.example.com"],
            "manage_reverse_zones": ["192.168.1"],
            "manage_dhcp_v4": False,
            "manage_dhcp_v6": False,
        }
    )

    test_distro = create_distro()
    test_profile = create_profile(test_distro.uid)
    test_system = cobbler_api.new_system(name="test", profile=test_profile.uid)
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.2"},
        dns={
            "name": "myhost.zone1.example.com",
            "common_names": ["asdf.zone1.example.com"],
        },
    )
    cobbler_api.add_network_interface(test_interface)

    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    mocker.stopall()

    assert_zone_has(
        "/var/lib/named/zone1.example.com",
        ["asdf", "CNAME", "myhost"],
    )

    zone2_lines = open("/var/lib/named/zone2.example.com").readlines()
    assert not any(
        "CNAME" in line for line in zone2_lines
    ), f"Unexpected CNAME leaked into unrelated zone2.example.com: {zone2_lines}"

    reverse_lines = open("/var/lib/named/192.168.1").readlines()
    assert not any(
        "CNAME" in line for line in reverse_lines
    ), f"Unexpected CNAME leaked into reverse zone 192.168.1: {reverse_lines}"

    mock_config_files.open_unknown.assert_not_called()


@pytest.mark.parametrize(
    "power_address,expected_record",
    [
        # expected_record is the record type and the (normalized) address of the "<host>-ipmi" record, empty for none
        pytest.param("192.168.1.200", ("A", "192.168.1.200"), id="ipv4_address"),
        pytest.param("2001:db8::200", ("AAAA", "2001:db8::200"), id="ipv6_address"),
        pytest.param(
            "2001:0DB8:0000:0000:0000:0000:0000:0200",
            ("AAAA", "2001:db8::200"),
            id="ipv6_address_is_normalized",
        ),
        pytest.param("bmc.zone1.example.com", (), id="hostname"),
        pytest.param("", (), id="unset"),
        # socket.inet_aton accepts all of the following, but none of them is a valid IPv4 address for a zone file.
        pytest.param("192.168.1.200 junk", (), id="trailing_garbage"),
        pytest.param(
            "192.168.1.200\n@ IN TXT injected", (), id="zone_record_injection"
        ),
        pytest.param("3232235976", (), id="integer_notation"),
        pytest.param("0xc0.168.1.200", (), id="hex_notation"),
        pytest.param("2001:db8::200 junk", (), id="ipv6_trailing_garbage"),
        pytest.param(
            "2001:db8::200\n@ IN TXT injected", (), id="ipv6_zone_record_injection"
        ),
        # a scoped address is accepted by the parser, but it is not valid in a zone file.
        pytest.param("fe80::1%eth0", (), id="ipv6_scoped_address"),
    ],
)
def test_bind_manage_ipmi_uses_power_address_option(
    mocker: "MockerFixture",
    cobbler_api: CobblerAPI,
    mock_config_files: MockFiles,
    create_distro: Callable[[], distro.Distro],
    create_profile: Callable[[str], profile.Profile],
    power_address: str,
    expected_record: Tuple[str, ...],
):
    """
    Test that with ``bind_manage_ipmi`` enabled the power address of a system, which is stored in the ``power`` option
    since V4.0.0, is read without errors. Only an IPv4 or IPv6 address results in an additional ``<host>-ipmi`` A or
    AAAA record, which contains the normalized address.
    """
    # Arrange
    settings = cobbler_api.settings()
    settings.from_dict(
        {
            "server": "cobbler.example.com",
            "manage_dns": True,
            "bind_manage_ipmi": True,
            "manage_forward_zones": ["zone1.example.com"],
            "manage_reverse_zones": ["192.168.1"],
            "manage_dhcp_v4": False,
            "manage_dhcp_v6": False,
        }
    )

    test_distro = create_distro()
    test_profile = create_profile(test_distro.uid)
    test_system = cobbler_api.new_system(name="test", profile=test_profile.uid)
    test_system.power.address = power_address
    cobbler_api.add_system(test_system)
    test_interface = cobbler_api.new_network_interface(
        system_uid=test_system.uid,
        name="default",
        ipv4={"address": "192.168.1.2"},
        dns={"name": "myhost.zone1.example.com"},
    )
    cobbler_api.add_network_interface(test_interface)

    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    mocker.stopall()

    assert_zone_has(
        "/var/lib/named/zone1.example.com",
        ["myhost", "IN", "A", "192.168.1.2"],
    )
    zone_lines = open("/var/lib/named/zone1.example.com").readlines()
    has_ipmi_record = any("myhost-ipmi" in line for line in zone_lines)
    assert has_ipmi_record == bool(expected_record), zone_lines
    assert not any("injected" in line for line in zone_lines), zone_lines
    if expected_record:
        record_type, address = expected_record
        assert_zone_has(
            "/var/lib/named/zone1.example.com",
            ["myhost-ipmi", "IN", record_type, address],
        )


@pytest.mark.skip("Advanced complicated test scenario for now.")
def test_write_configs_zone_template(cobbler_api: CobblerAPI):
    """
    Test to verfiy that writing zone templates via "write_configs()" works as expected.
    """
    # Arrange
    # TODO Mock zone specific template /etc/cobbler/zone_templates/{zone}
    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    # TODO: Mock that template was read
    assert False


@pytest.mark.skip("Advanced complicated test scenario for now.")
def test_chrooted_named(cobbler_api: CobblerAPI):
    """
    Test to verify that a chrooted named can be detected and dealt with.
    """
    # Arrange
    manager = bind.get_manager(cobbler_api)

    # Act
    manager.write_configs()

    # Assert
    # TODO: Assert that correct paths are trying to be written
    assert False


def test_manager_restart_service(mocker: "MockerFixture", cobbler_api: CobblerAPI):
    """
    Test if the manager is able to correctly handle restarting the named server on different distros.
    """
    # Arrange
    manager = bind.get_manager(cobbler_api)
    mocked_service_name = mocker.patch(
        "cobbler.utils.named_service_name", autospec=True, return_value="named"
    )
    mocked_process_management_module = mocker.MagicMock()
    mocked_process_management_module.restart_service.return_value = 0
    mocker.patch.object(
        cobbler_api,
        "get_process_management_module",
        return_value=mocked_process_management_module,
    )

    # Act
    result = manager.restart_service()

    # Assert
    assert mocked_service_name.call_count == 1
    mocked_process_management_module.restart_service.assert_called_with(
        cobbler_api, "named"
    )
    assert result == 0
