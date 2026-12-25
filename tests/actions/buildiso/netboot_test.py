"""Netboot ISO generation for a profile of a RedHat-like distro (issue #3893)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cobbler import utils
from cobbler.actions.buildiso.netboot import NetbootBuildiso


class FakeCollection(list):
    def find(self, name: str):
        return next((item for item in self if item.name == name), None)


@pytest.mark.parametrize(
    "os_version,expected_option", [("rhel9", "inst.ks="), ("rhel6", "ks=")]
)
def test_netboot_iso_with_redhat_profile(mocker, tmp_path, os_version, expected_option):
    # Arrange
    for name in ("buildiso", "isolinux_menuentry", "grub_menuentry"):
        tmp_path.joinpath(f"{name}.template").write_text("", encoding="UTF-8")
    distro = SimpleNamespace(
        name="rocky",
        breed="redhat",
        os_version=os_version,
        arch=None,
        kernel="/k",
        initrd="/i",
    )
    profile = SimpleNamespace(name="web", get_conceptual_parent=lambda: distro)
    api = MagicMock()
    api.settings.return_value.iso_template_dir = str(tmp_path)
    api.settings.return_value.server = "192.0.2.1"
    api.profiles.return_value = FakeCollection([profile])
    api.systems.return_value = FakeCollection()
    mocker.patch.object(
        utils,
        "blender",
        return_value={
            "server": "192.0.2.1",
            "http_port": 80,
            "autoinstall": "default.ks",
            "autoinstall_meta": {},
            "kernel_options": {},
        },
    )
    builder = NetbootBuildiso(api)
    builder.templar.render = lambda template, **kwargs: kwargs["search_table"].get(
        "append_line", ""
    )
    mocker.patch.object(builder, "parse_distro", return_value=distro)
    mocker.patch.object(builder, "_prepare_buildisodir", return_value=str(tmp_path))
    mocker.patch.object(
        builder,
        "create_buildiso_dirs",
        return_value=SimpleNamespace(root=tmp_path, isolinux=tmp_path, grub=tmp_path),
    )
    for method in (
        "_copy_isolinux_files",
        "_copy_boot_files",
        "_create_esp_image_file",
        "_copy_grub_into_esp",
        "_generate_iso",
    ):
        mocker.patch.object(builder, method)
    mocker.patch.object(builder, "_find_distro_source", side_effect=ValueError)

    # Act
    builder.run(distro_name="rocky")

    # Assert
    config = tmp_path.joinpath("isolinux.cfg").read_text()
    assert (
        f" {expected_option}http://192.0.2.1:80/cblr/svc/op/autoinstall/profile/web"
        in config
    )
