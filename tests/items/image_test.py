"""
Tests that validate the functionality of the module that is responsible for providing image related functionality.
"""

from typing import TYPE_CHECKING, Any, Callable

import pytest

from cobbler import enums
from cobbler.api import CobblerAPI
from cobbler.items.image import Image
from cobbler.settings import Settings
from cobbler.utils import signatures

from tests.conftest import does_not_raise

if TYPE_CHECKING:
    from pytest_mock import MockerFixture


@pytest.fixture(name="test_settings")
def fixture_test_settings(mocker: "MockerFixture", cobbler_api: CobblerAPI) -> Settings:
    """
    Fixture for test settings using a mock CobblerAPI.
    """
    settings = mocker.MagicMock(name="image_setting_mock", spec=cobbler_api.settings())
    orig = cobbler_api.settings()
    for key in orig.to_dict():
        setattr(settings, key, getattr(orig, key))
    return settings


def test_object_creation(cobbler_api: CobblerAPI):
    """
    Test that an Image object can be created.
    """
    # Arrange

    # Act
    image = Image(cobbler_api)

    # Arrange
    assert isinstance(image, Image)


def test_make_clone(cobbler_api: CobblerAPI):
    """
    Test cloning of an Image object.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    result = image.make_clone()

    # Assert
    assert image != result


def test_make_clone_with_template(cobbler_api: CobblerAPI):
    """
    Test cloning of an Image object with a concrete Template.
    """
    # Arrange
    image = Image(cobbler_api)
    image.autoinstall = "built-in-sample.ks"  # type: ignore

    # Act
    result = image.make_clone()

    # Assert
    assert image != result


def test_arch(cobbler_api: CobblerAPI):
    """
    Test the architecture property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.arch = "x86_64"  # type: ignore

    # Assert
    assert image.arch == enums.Archs.X86_64


def test_autoinstall(cobbler_api: CobblerAPI):
    """
    Test the autoinstall property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.autoinstall = ""  # type: ignore[assignment]

    # Assert
    assert image.autoinstall is None


def test_autoinstall_inherited_from_empty_settings_default(cobbler_api: CobblerAPI):
    """
    Test that an image resolves ``autoinstall`` to ``None`` if it inherits and the default from the settings is an empty
    string (interactive installations by default).
    """
    # Arrange
    cobbler_api.settings().autoinstall = ""
    image = Image(cobbler_api)

    # Act
    result = image.autoinstall

    # Assert
    assert result is None


def test_file(cobbler_api: CobblerAPI):
    """
    Test the file property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.file = "/tmp/test"

    # Assert
    assert image.file == "/tmp/test"


def test_os_version(cobbler_api: CobblerAPI):
    """
    Test the OS version property of Image.
    """
    # Arrange
    signatures.load_signatures("/var/lib/cobbler/distro_signatures.json")
    image = Image(cobbler_api)
    image.breed = "suse"

    # Act
    image.os_version = "sles15generic"

    # Assert
    assert image.os_version == "sles15generic"


def test_breed(cobbler_api: CobblerAPI):
    """
    Test the breed property of Image.
    """
    # Arrange
    signatures.load_signatures("/var/lib/cobbler/distro_signatures.json")
    image = Image(cobbler_api)

    # Act
    image.breed = "suse"

    # Assert
    assert image.breed == "suse"


def test_image_type(cobbler_api: CobblerAPI):
    """
    Test the image type property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.image_type = enums.ImageTypes.DIRECT

    # Assert
    assert image.image_type == enums.ImageTypes.DIRECT


@pytest.mark.parametrize(
    "value,expected",
    [
        ("direct", enums.ImageTypes.DIRECT),
        ("iso", enums.ImageTypes.ISO),
        ("memdisk", enums.ImageTypes.MEMDISK),
        ("virt-clone", enums.ImageTypes.VIRT_CLONE),
        ("VIRT_CLONE", enums.ImageTypes.VIRT_CLONE),
    ],
)
def test_image_type_from_value_string(
    cobbler_api: CobblerAPI, value: str, expected: enums.ImageTypes
):
    """
    Regression test: the setter used to look up a string exclusively by upper-cased enum
    member *name* (``enums.ImageTypes[value.upper()]``). ImageTypes.VIRT_CLONE's member name
    uses an underscore while its own documented value uses a hyphen ("virt-clone"), so setting
    image_type to the value every caller is actually documented to use raised ValueError. Both
    the enum's value string and its legacy member-name spelling must keep working.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.image_type = value  # type: ignore[assignment]

    # Assert
    assert image.image_type == expected


def test_virt_cpus(cobbler_api: CobblerAPI):
    """
    Test the virtualization CPU count property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.cpus = 5

    # Assert
    assert image.virt.cpus == 5


def test_network_count(cobbler_api: CobblerAPI):
    """
    Test the network count property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.network_count = 2

    # Assert
    assert image.network_count == 2


def test_virt_auto_boot(cobbler_api: CobblerAPI):
    """
    Test the virtualization auto boot property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.auto_boot = False

    # Assert
    assert not image.virt.auto_boot


@pytest.mark.parametrize(
    "input_virt_file_size,expected_exception,expected_result",
    [
        (15.0, does_not_raise(), 15.0),
        (15, does_not_raise(), 15.0),
        ("<<inherit>>", does_not_raise(), 5.0),
    ],
)
def test_virt_file_size(
    cobbler_api: CobblerAPI,
    input_virt_file_size: Any,
    expected_exception: Any,
    expected_result: float,
):
    """
    Test the virtualization file size property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    with expected_exception:
        image.virt.file_size = input_virt_file_size

        # Assert
        assert image.virt.file_size == expected_result


def test_virt_disk_driver(cobbler_api: CobblerAPI):
    """
    Test the virtualization disk driver property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.disk_driver = enums.VirtDiskDrivers.RAW

    # Assert
    assert image.virt.disk_driver == enums.VirtDiskDrivers.RAW


def test_virt_uefi(cobbler_api: CobblerAPI):
    """
    Test the virtualization UEFI boot property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.uefi = True

    # Assert
    assert image.virt.uefi is True


def test_virt_ram(cobbler_api: CobblerAPI):
    """
    Test the virtualization RAM property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.ram = 5

    # Assert
    assert image.virt.ram == 5


def test_virt_type(cobbler_api: CobblerAPI):
    """
    Test the virtualization type property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.type = enums.VirtType.AUTO

    # Assert
    assert image.virt.type == enums.VirtType.AUTO


def test_virt_bridge(cobbler_api: CobblerAPI):
    """
    Test the virtualization bridge property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt_bridge = "testbridge"

    # Assert
    assert image.virt_bridge == "testbridge"


def test_virt_path(cobbler_api: CobblerAPI):
    """
    Test the virtualization path property.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.virt.path = ""

    # Assert
    assert image.virt.path == ""


def test_menu(cobbler_api: CobblerAPI):
    """
    Test the menu property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.menu = ""

    # Assert
    assert image.menu == ""


def test_display_name(cobbler_api: CobblerAPI):
    """
    Test the display name property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.display_name = ""

    # Assert
    assert image.display_name == ""


def test_supported_boot_loaders(cobbler_api: CobblerAPI):
    """
    Test supported boot loaders for Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act & Assert
    assert image.supported_boot_loaders == [
        enums.BootLoader.GRUB,
        enums.BootLoader.PXE,
        enums.BootLoader.IPXE,
    ]


def test_boot_loaders(cobbler_api: CobblerAPI):
    """
    Test the boot loaders property of Image.
    """
    # Arrange
    image = Image(cobbler_api)

    # Act
    image.boot_loaders = ""  # type: ignore

    # Assert
    assert image.boot_loaders == []


def test_boot_loaders_accepts_valid_string_list(cobbler_api: CobblerAPI):
    """
    Regression test: the setter's subset check compared the raw, unconverted ``boot_loaders``
    input against the enum-valued ``supported_boot_loaders`` instead of the converted
    ``boot_loaders_split``. ``BootLoader`` is a plain ``enum.Enum`` (not a ``str`` subclass), so
    e.g. ``"grub" == BootLoader.GRUB`` is ``False`` - every string list was rejected regardless of
    validity. Only the ``""`` early-return branch (see ``test_boot_loaders`` above) was ever
    covered before, masking this.
    """
    # Arrange
    signatures.load_signatures("/var/lib/cobbler/distro_signatures.json")
    image = Image(cobbler_api)

    # Act: default breed/os_version resolve to the generic x86_64 fallback, which allows grub.
    image.boot_loaders = ["grub"]  # type: ignore[method-assign]

    # Assert
    assert image.boot_loaders == [enums.BootLoader.GRUB]

    # vmware/esxi67 on x86_64 only supports pxe/ipxe - grub is a valid BootLoader value, just not
    # one this breed supports, which is what actually exercises the subset check (as opposed to
    # an unrecognized name, which would instead raise during enum conversion).
    image.breed = "vmware"  # type: ignore[method-assign]
    image.os_version = "esxi67"  # type: ignore[method-assign]
    with pytest.raises(ValueError):
        image.boot_loaders = ["grub"]  # type: ignore[method-assign]


def test_supported_boot_loaders_cache_invalidated_on_breed_change(
    cobbler_api: CobblerAPI,
):
    """
    Regression test (mirrors the identical ``Distro`` bug): ``supported_boot_loaders`` is lazily
    computed and cached on first access. The ``breed``/``os_version`` setters must drop that
    cache, otherwise changing either of them on an already-used image leaves ``boot_loaders``
    validated against the old breed's allowed set forever.
    """
    # Arrange
    signatures.load_signatures("/var/lib/cobbler/distro_signatures.json")
    test_image = Image(cobbler_api)

    # Prime the cache against the default breed/os_version (generic x86_64 fallback includes grub).
    assert enums.BootLoader.GRUB in test_image.supported_boot_loaders

    # Act: vmware/esxi67 on x86_64 only supports pxe/ipxe, not grub.
    test_image.breed = "vmware"  # type: ignore[method-assign]
    test_image.os_version = "esxi67"  # type: ignore[method-assign]

    # Assert
    assert enums.BootLoader.GRUB not in test_image.supported_boot_loaders
    with pytest.raises(ValueError):
        test_image.boot_loaders = ["grub"]  # type: ignore[method-assign]


def test_boot_loaders_validated_against_resolved_breed_during_deserialize(
    cobbler_api: CobblerAPI,
):
    """
    Regression test (mirrors the identical ``Distro`` bug): ``_FROM_DICT_PRIORITY_KEYS`` did not
    include ``breed``/``os_version``, so during ``from_dict()`` deserialization ``boot_loaders``
    could be applied before ``breed``/``os_version`` were, validating against the generic x86_64
    fallback instead of the real, narrower signature for the resolved breed.
    """
    # Arrange
    signatures.load_signatures("/var/lib/cobbler/distro_signatures.json")
    # vmware/esxi67 on x86_64 only supports pxe/ipxe, not grub. "boot_loaders" is deliberately
    # the first key here to reproduce the pre-fix ordering (dict/kwarg order is preserved).
    item_dict = {
        "boot_loaders": ["grub"],
        "breed": "vmware",
        "os_version": "esxi67",
    }

    # Act / Assert
    with pytest.raises(ValueError):
        Image(cobbler_api, **item_dict)


def test_to_dict(create_image: Callable[[], Image]):
    """
    Test the to_dict method of Image.
    """
    # Arrange
    test_image = create_image()

    # Act
    result = test_image.to_dict(resolved=False)

    # Assert
    assert isinstance(result, dict)
    assert result.get("autoinstall") == enums.VALUE_INHERITED


def test_to_dict_resolved(create_image: Callable[[], Image]):
    """
    Test the to_dict method with resolved values.
    """
    # Arrange
    test_image = create_image()

    # Act
    result = test_image.to_dict(resolved=True)

    # Assert
    assert isinstance(result, dict)
    assert result.get("autoinstall", {}).get("name") == "built-in-default.ks"
    assert enums.VALUE_INHERITED not in str(result)


def test_inheritance(
    mocker: "MockerFixture", cobbler_api: CobblerAPI, test_settings: Settings
):
    """
    Checking that inherited properties are correctly inherited from settings and
    that the <<inherit>> value can be set for them.
    """
    # Arrange
    mocker.patch.object(cobbler_api, "settings", return_value=test_settings)
    test_template = cobbler_api.new_template(
        name="test_inheritance", template_type="cheetah"
    )
    cobbler_api.add_template(test_template)
    image = Image(cobbler_api)

    # Act
    for key, key_value in image.__dict__.items():
        if key_value == enums.VALUE_INHERITED:
            new_key = key[1:].lower()
            new_value = getattr(image, new_key)
            settings_name = new_key
            if new_key == "owners":
                settings_name = "default_ownership"
            if hasattr(test_settings, f"default_{settings_name}"):
                settings_name = f"default_{settings_name}"
            if hasattr(test_settings, settings_name):
                setting = getattr(test_settings, settings_name)
                if isinstance(setting, str):
                    new_value = "test_inheritance"
                elif isinstance(setting, bool):
                    new_value = True
                elif isinstance(setting, int):
                    new_value = 1
                elif isinstance(setting, float):
                    new_value = 1.0
                elif isinstance(setting, dict):
                    new_value = {"test_inheritance": "test_inheritance"}
                elif isinstance(setting, list):
                    new_value = ["test_inheritance"]
                setattr(test_settings, settings_name, new_value)

            prev_value = getattr(image, new_key)
            setattr(image, new_key, enums.VALUE_INHERITED)

            # Assert
            if key == "_autoinstall":
                assert prev_value == test_template
            else:
                assert prev_value == new_value
            assert prev_value == getattr(image, new_key)
