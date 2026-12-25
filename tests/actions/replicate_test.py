"""
Tests that validate the functionality of the module that is responsible for replicating a Cobbler master.
"""

import pytest

from cobbler import utils
from cobbler.actions.replicate import Replicate


@pytest.fixture(name="remote_distro")
def fixture_remote_distro(create_distro):
    """
    Creates a distro and returns it the way the XML-RPC API of the master sends it.
    """
    distro = create_distro(name="replicated_distro")
    distro.remote_boot_kernel = "http://192.168.1.1/vmlinuz"
    distro.remote_boot_initrd = "http://192.168.1.1/initrd"
    return utils.strip_none(distro.to_dict())


@pytest.fixture(name="replicate_obj")
def fixture_replicate_obj(cobbler_api):
    """
    Creates an object that replicates the distro "replicated_distro".
    """
    replicate_obj = Replicate(cobbler_api)
    replicate_obj.must_include = {"distro": {"replicated_distro": 1}}
    return replicate_obj


def test_add_objects_not_on_local(caplog, cobbler_api, replicate_obj, remote_distro):
    """
    Test that a distro that only exists on the master is added.
    """
    # Arrange
    cobbler_api.remove_distro("replicated_distro")
    replicate_obj.local_data = {"distro": []}
    replicate_obj.remote_data = {"distro": [remote_distro]}

    # Act
    replicate_obj.add_objects_not_on_local("distro")

    # Assert
    result = cobbler_api.find_distro("replicated_distro")
    assert result.uid == remote_distro["uid"]
    assert result.remote_boot_kernel == "http://192.168.1.1/vmlinuz"
    assert result.remote_grub_kernel == "(http,192.168.1.1)/vmlinuz"
    assert result.remote_grub_initrd == "(http,192.168.1.1)/initrd"
    assert "failed to add" not in caplog.text


def test_replace_objects_newer_on_remote(caplog, cobbler_api, replicate_obj, remote_distro):
    """
    Test that a distro that is newer on the master is updated.
    """
    # Arrange
    replicate_obj.local_data = {"distro": [remote_distro]}
    replicate_obj.remote_data = {
        "distro": [dict(remote_distro, comment="new comment", mtime=remote_distro["mtime"] + 1)]
    }

    # Act
    replicate_obj.replace_objects_newer_on_remote("distro")

    # Assert
    result = cobbler_api.find_distro("replicated_distro")
    assert result.uid == remote_distro["uid"]
    assert result.comment == "new comment"
    assert result.remote_grub_kernel == "(http,192.168.1.1)/vmlinuz"
    assert "failed to update" not in caplog.text
