"""
This module contains all code related to the Cobbler XML-RPC API.

Changelog:

Schema: From -> To

Current Schema: Please refer to the documentation visible of the individual methods.

V4.0.0
    * Added:
        * Create, Read, Update & Delete methods for the new item types: ``NetworkInterface``, ``Template``,
          ``DistroGroup``, ``ProfileGroup``, ``SystemGroup``
        * ``set_item_resolved_value``
        * ``input_string_or_list_no_inherit``
        * ``input_string_or_list``
        * ``input_string_or_dict``
        * ``input_string_or_dict_no_inherit``
        * ``input_boolean``
        * ``input_int``
        * New transactional API: ``transaction_begin``, ``transaction_commit``, ``transaction_abort``, plus
          supporting ``TransactionItemModifications``, ``TransactionTuple``, ``UnsavedItemsTuple`` named tuples
        * Generic template RPCs: ``new_template``,
          ``get_template``/``get_template_content``/``get_template_handle``, ``save_template``, ``modify_template``,
          ``templates_refresh_content``, ``background_templates_refresh_content``
        * ``background_signature_reload``, ``get_tftp_file``
    * Changed:
        * ``get_random_mac``: Change default ``virt_type`` to ``kvm``
        * ``remove_item`` and all ``remove_<type>`` methods: Require an item handle (object id) instead of the name
          of the item, matching the contract of ``modify_item``. Clients that only know the name of an item have to
          retrieve a handle via ``get_item_handle`` or ``get_<type>_handle`` first.
        * ``get_item`` and all ``get_<type>`` methods: Require an item handle (object id) instead of the name
          of the item, matching the contract of ``modify_item``. Clients that only know the name of an item have to
          retrieve a handle via ``get_item_handle`` or ``get_<type>_handle`` first.
    * Removed:
        * ``xapi_object_edit``: Remove all-in-one edit method for the CLI
        * ``copy_file``/``copy_mgmtclass``/``copy_package``/``copy_resource``, corresponding
          ``remove_*``/``rename_*``/``new_*``/``add_*``/``find_*``/``get_*_since`` methods, and
          ``files``/``mgmtclasses``/``packages`` collection properties (File/Mgmtclass/Package/Resource item types
          removed entirely, see ``cobbler.items.abstract.bootable_item`` changelog)
        * Autoinstall-snippet/template-specific RPCs replaced by the generic ``*_template`` methods above:
          ``generate_profile_autoinstall``, ``generate_system_autoinstall``, ``get_autoinstall_snippets``,
          ``get_autoinstall_templates``, ``read_autoinstall_snippet``, ``read_autoinstall_template``,
          ``remove_autoinstall_snippet``, ``remove_autoinstall_template``, ``write_autoinstall_snippet``,
          ``write_autoinstall_template``
        * ``__interface_edits``, ``__is_interface_field``: Removed along with ``System``'s direct ownership of
          interface fields; see ``cobbler.items.network_interface`` changelog

V3.3.4
    * No changes

V3.3.3
    * Added:
        * ``get_item_resolved_value``
        * ``dump_vars``

V3.3.2
    * No changes

V3.3.1
    * Changed:
        * ``background_mkgrub``: Renamed to ``background_mkloaders``

V3.3.0
    * Added:
        * ``background_syncsystems``
        * ``background_mkgrub``
        * ``get_menu``
        * ``find_menu``
        * ``get_menu_handle``
        * ``remove_menu``
        * ``copy_menu``
        * ``rename_menu``
        * ``new_menu``
        * ``modify_menu``
        * ``save_menu``
        * ``get_valid_distro_boot_loaders``
        * ``get_valid_image_boot_loaders``
        * ``get_valid_profile_boot_loaders``
        * ``get_valid_system_boot_loaders``
        * ``get_menus_since``
        * ``get_menu_as_rendered``
    * Changed:
        * ``generate_gpxe``: Renamed to ``generate_ipxe``
    * Removed:
        * ``background_dlcontent``
        * ``get_distro_for_koan``
        * ``get_profile_for_koan``
        * ``get_system_for_koan``
        * ``get_repo_for_koan``
        * ``get_image_for_koan``
        * ``get_mgmtclass_for_koan``
        * ``get_package_for_koan``
        * ``get_file_for_koan``
        * ``get_file_for_koan``

V3.2.2
    * No changes

V3.2.1
    * Added:
        * ``auto_add_repos``

V3.2.0
    * No changes

V3.1.2
    * No changes

V3.1.1
    * No changes

V3.1.0
    * No changes

V3.0.1
    * No changes

V3.0.0
    * Added:
        * ``generate_profile_autoinstall``
        * ``generate_system_autoinstall``
        * ``get_valid_archs``
        * ``read_autoinstall_template``
        * ``write_autoinstall_template``
        * ``remove_autoinstall_template``
        * ``read_autoinstall_snippet``
        * ``write_autoinstall_snippet``
        * ``remove_autoinstall_snippet``
    * Changed:
        * ``get_kickstart_templates``: Renamed to ``get_autoinstall_templates``
        * ``get_snippets``: Renamed to ``get_autoinstall_snippets``
        * ``is_kickstart_in_use``: Renamed to ``is_autoinstall_in_use``
        * ``generate_kickstart``: Renamed to ``generate_autoinstall``
    * Removed:
        * ``update``
        * ``read_or_write_kickstart_template``
        * ``read_or_write_snippet``

V2.8.5
    * Inital tracking of changes.

"""

# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2006-2009, Red Hat, Inc and Others
# SPDX-FileCopyrightText: Michael DeHaan <michael.dehaan AT gmail>

import base64
import errno
import fcntl
import keyword
import logging
import os
import random
import re
import socket
import stat
import threading
import time
import xmlrpc.server
from socketserver import ThreadingMixIn
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    NamedTuple,
    Optional,
    Sequence,
    Tuple,
    Type,
    Union,
    cast,
)
from xmlrpc.server import SimpleXMLRPCRequestHandler

from cobbler import enums, utils
from cobbler.cexceptions import CX, CobblerAuthorizationError, CobblerItemNotFoundError
from cobbler.items import network_interface, system
from cobbler.items.abstract import base_item
from cobbler.items.abstract import bootable_item as item
from cobbler.items.abstract.inheritable_item import InheritableItem
from cobbler.items.options import base as options_base
from cobbler.utils.event import CobblerEvent
from cobbler.utils.thread import CobblerThread
from cobbler.validate import (
    validate_autoinstall_script_name,
    validate_obj_name,
    validate_obj_type,
    validate_uuid,
)

if TYPE_CHECKING:
    import xmlrpc.client

    from cobbler.api import CobblerAPI
    from cobbler.cobbler_collections.collection import ITEM
    from cobbler.items.abstract.base_item import BaseItem
    from cobbler.items.abstract.bootable_item import BootableItem
    from cobbler.items.distro import Distro
    from cobbler.items.image import Image
    from cobbler.items.profile import Profile
    from cobbler.items.template import Template


EVENT_TIMEOUT = 7 * 24 * 60 * 60  # 1 week
CACHE_TIMEOUT = 10 * 60  # 10 minutes


class TransactionItemModifications(NamedTuple):
    """
    This tuple is providing named access to a changelog of values that can be used to updated indicies later onwards.
    """

    attribute: List[str]
    old_value: Any
    new_value: Any


class TransactionTuple(NamedTuple):
    """
    This tuple is providing named access to values that are saved for a single object inside a single transaction.
    """

    what: str
    ref: "InheritableItem"
    to_delete: bool
    mtime: float
    uid: str
    item_modifications: List[TransactionItemModifications]
    # The exact check_access() resource string used when this operation was staged (e.g.
    # "new_profile", "copy_profile", "modify_profile", "remove_profile") - carried through so
    # transaction_commit()'s re-authorization check (G-01c) re-asserts the very same check, not a
    # coarser approximation that could deny (or wrongly allow) under a resource-name-sensitive
    # authorization module.
    resource: str
    # For a copy_item()/rename_item() entry, the uid of the live object this one was cloned from;
    # None for every other kind of entry. A copy's/rename's own uid is brand new and never
    # persisted, so the generic live-object lookup in transaction_commit()'s re-authorization loop
    # always finds nothing for it and would otherwise silently fall back to the frozen clone's
    # owners - masking an access change made to the real, live source object between staging and
    # commit. source_uid lets that recheck target the actual live object instead.
    source_uid: Optional[str]


class UnsavedItemsTuple(NamedTuple):
    """
    This tuple is providing named access to values that are not yet saved to the daemon of Cobbler.
    """

    time: float
    item: "BaseItem"


class EditingItemTuple(NamedTuple):
    """
    Values captured for a classic (non-transaction) edit of an existing item: a private clone
    that modify_item() mutates instead of the live object, and the live object's mtime at
    clone time, so save_item() can detect a concurrent modification.
    """

    what: str
    ref: "BaseItem"
    mtime: float
    time: float


class CobblerXMLRPCInterface:
    """
    This is the interface used for all XMLRPC methods, for instance, as used by koan or CobblerWeb.

    Most read-write operations require a token returned from "login". Read operations do not.
    """

    def __init__(self, api: "CobblerAPI"):
        """
        Constructor. Requires a Cobbler API handle.

        :param api: The api to use for resolving the required information.
        """
        self.api = api
        self.logger = logging.getLogger()
        self.token_cache: Dict[str, Tuple[Any, ...]] = {}
        self.unsaved_items: Dict[str, UnsavedItemsTuple] = {}
        self.transactions: Dict[str, Dict[str, TransactionTuple]] = {}
        self.editing_items: Dict[str, Dict[str, EditingItemTuple]] = {}
        # Guards read-then-check-then-stage of a clone in editing_items: without it, two
        # concurrent calls for the same (token, object_id) could race and discard one clone.
        self.editing_items_lock = threading.Lock()
        self.timestamp = self.api.last_modified_time()
        self.events: Dict[str, CobblerEvent] = {}
        self.shared_secret = utils.get_shared_secret()
        random.seed(time.time())
        # Semaphore that suspends the execution of the background_load_items when the execution
        # of any command or any other task begins until it finishes.
        self.load_items_lock = threading.Semaphore()

    def check(self, token: str) -> List[str]:
        """
        Returns a list of all the messages/warnings that are things that admin may want to correct about the
        configuration of the Cobbler server. This has nothing to do with "check_access" which is an auth/authz function
        in the XMLRPC API.

        :param token: The API-token obtained via the login() method.
        :return: A list of things to address.
        """
        self.check_access(token, "check")
        return self.api.check()

    def background_buildiso(self, options: Dict[str, Any], token: str) -> str:
        """
        Generates an ISO in /var/www/cobbler/pub that can be used to install profiles without using PXE.

        :param options: This parameter does contain the options passed from the CLI or remote API who called this.
                         "profiles"/"systems" are lists of uids, "distro" is a uid.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """
        webdir = self.api.settings().webdir

        def runner(self: CobblerThread):
            def resolve_uids(
                find_method: Callable[..., Any], uids: Optional[List[str]]
            ) -> Optional[List[Any]]:
                if not uids:
                    return None
                resolved: List[Any] = []
                for uid in uids:
                    obj = find_method(uid=uid)
                    if obj is None or isinstance(obj, list):
                        self.logger.warning('"%s" is not a valid uid', uid)
                        continue
                    resolved.append(obj)
                return resolved

            distro_uid = self.options.get("distro", None)
            distro_obj = None
            if distro_uid:
                distro_obj = self.remote.api.find_distro(uid=distro_uid)
                if distro_obj is None or isinstance(distro_obj, list):
                    raise ValueError(f'Distro with uid "{distro_uid}" not found')

            self.remote.api.build_iso(
                self.options.get("iso", webdir + "/pub/generated.iso"),
                resolve_uids(
                    self.remote.api.find_profile, self.options.get("profiles", None)
                ),
                resolve_uids(
                    self.remote.api.find_system, self.options.get("systems", None)
                ),
                self.options.get("buildisodir", ""),
                distro_obj,
                self.options.get("standalone", False),
                self.options.get("airgapped", False),
                self.options.get("source", ""),
                self.options.get("exclude_dns", False),
                self.options.get("exclude_systems", False),
                self.options.get("xorrisofs_opts", ""),
                self.options.get("esp", None),
            )

        def on_done(self: CobblerThread):
            if self.options.get("iso", "") == webdir + "/pub/generated.iso":
                msg = 'ISO now available for <A HREF="/cobbler/pub/generated.iso">download</A>'
                self.remote._new_event(msg)

        return self.__start_task(
            runner, token, "buildiso", "Build Iso", options, on_done
        )

    def background_aclsetup(self, options: Dict[str, Any], token: str) -> str:
        """
        Get the acl configuration from the config and set the acls in the backgroud.

        :param options: A dict which may contain the "adduser", "addgroup", "removeuser" and "removegroup" keys, all
            of which are forwarded as-is to :meth:`cobbler.api.CobblerAPI.acl_config`.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: CobblerThread):
            self.remote.api.acl_config(
                self.options.get("adduser", None),
                self.options.get("addgroup", None),
                self.options.get("removeuser", None),
                self.options.get("removegroup", None),
            )

        return self.__start_task(
            runner, token, "aclsetup", "(CLI) ACL Configuration", options
        )

    def background_sync(self, options: Dict[str, Any], token: str) -> str:
        """
        Run a full Cobbler sync in the background.

        :param options: Possible options: verbose, dhcp, dns
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: CobblerThread):
            if isinstance(self.options, list):
                raise ValueError("options for background_sync need to be dict!")
            what: List[str] = []
            if self.options.get("dhcp", False):
                what.append("dhcp")
            if self.options.get("dns", False):
                what.append("dns")
            self.remote.api.sync(self.options.get("verbose", False), what=what)

        return self.__start_task(runner, token, "sync", "Sync", options)

    def background_syncsystems(self, options: Dict[str, Any], token: str) -> str:
        """
        Run a lite Cobbler sync in the background with only systems specified.

        :param options: A dict with a "systems" key (list of system uids) and a "verbose" key.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task that was started.
        """

        def runner(self: "CobblerThread"):
            if isinstance(self.options, list):
                raise ValueError("options for background_syncsystems need to be dict!")
            system_objs: List["system.System"] = []
            for system_uid in self.options.get("systems", []):
                system_obj = self.remote.api.find_system(uid=system_uid)
                if system_obj is None or isinstance(system_obj, list):
                    self.logger.info(
                        'did not find any system with uid "%s"', system_uid
                    )
                    continue
                system_objs.append(system_obj)
            self.remote.api.sync_systems(
                system_objs, self.options.get("verbose", False)
            )

        return self.__start_task(runner, token, "syncsystems", "Syncsystems", options)

    def background_hardlink(self, options: Dict[str, Any], token: str) -> str:
        """
        Hardlink all files as a background task.

        :param options: No additional parameters needed.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            self.remote.api.hardlink()

        return self.__start_task(runner, token, "hardlink", "Hardlink", options)

    def background_validate_autoinstall_files(
        self, options: Dict[str, Any], token: str
    ) -> str:
        """
        Validate all autoinstall files in the background.

        :param options: No additional parameters needed.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            self.remote.api.autoinstall_mgr.validate_autoinstall_files()

        return self.__start_task(
            runner,
            token,
            "validate_autoinstall_files",
            "Automated installation files validation",
            options,
        )

    def background_replicate(self, options: Dict[str, Any], token: str) -> str:
        """
        Replicate Cobbler in the background to another Cobbler instance.

        :param options: A dict which may contain the "master", "port", "distro_patterns", "profile_patterns",
            "system_patterns", "repo_patterns", "image_patterns", "menu_patterns", "template_patterns",
            "network_interface_patterns", "distro_group_patterns", "profile_group_patterns",
            "system_group_patterns", "prune", "omit_data", "sync_all" and "use_ssl" keys, all of which are
            forwarded as-is to :meth:`cobbler.api.CobblerAPI.replicate`.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            # FIXME: defaults from settings here should come from views, fix in views.py
            if isinstance(self.options, list):
                raise ValueError("options for background_replicate need to be dict!")
            self.remote.api.replicate(
                cobbler_master=self.options.get("master", None),
                port=self.options.get("port", ""),
                distro_patterns=self.options.get("distro_patterns", ""),
                profile_patterns=self.options.get("profile_patterns", ""),
                system_patterns=self.options.get("system_patterns", ""),
                repo_patterns=self.options.get("repo_patterns", ""),
                image_patterns=self.options.get("image_patterns", ""),
                menu_patterns=self.options.get("menu_patterns", ""),
                template_patterns=self.options.get("template_patterns", ""),
                network_interface_patterns=self.options.get(
                    "network_interface_patterns", ""
                ),
                distro_group_patterns=self.options.get("distro_group_patterns", ""),
                profile_group_patterns=self.options.get("profile_group_patterns", ""),
                system_group_patterns=self.options.get("system_group_patterns", ""),
                prune=self.options.get("prune", False),
                omit_data=self.options.get("omit_data", False),
                sync_all=self.options.get("sync_all", False),
                use_ssl=self.options.get("use_ssl", False),
            )

        return self.__start_task(runner, token, "replicate", "Replicate", options)

    def background_import(self, options: Dict[str, Any], token: str) -> str:
        """
        Import an ISO image in the background.

        :param options: A dict which may contain the "path", "name", "available_as", "autoinstall_file",
            "rsync_flags", "arch", "breed" and "os_version" keys, all of which are forwarded as-is to
            :meth:`cobbler.api.CobblerAPI.import_tree`.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            if isinstance(self.options, list):
                raise ValueError("options for background_import need to be dict!")
            # XML-RPC has no way to transmit None for an optional string parameter (no allow_none), so clients send
            # an empty string instead. Normalize those back to None here so they get the real defaults.
            available_as = self.options.get("available_as", None)
            if available_as == "":
                available_as = None
            autoinstall_file = self.options.get("autoinstall_file", None)
            if autoinstall_file == "":
                autoinstall_file = None
            rsync_flags = self.options.get("rsync_flags", None)
            if rsync_flags == "":
                rsync_flags = None
            arch = self.options.get("arch", None)
            if arch == "":
                arch = None
            breed = self.options.get("breed", None)
            if breed == "":
                breed = None
            os_version = self.options.get("os_version", None)
            if os_version == "":
                os_version = None
            self.remote.api.import_tree(
                self.options.get("path", None),  # type: ignore
                self.options.get("name", None),  # type: ignore
                available_as,
                autoinstall_file,
                rsync_flags,
                arch,
                breed,
                os_version,
            )

        return self.__start_task(runner, token, "import", "Media import", options)

    def background_reposync(self, options: Dict[str, Any], token: str) -> str:
        """
        Run a reposync in the background.

        :param options: A dict with a "repos" key (list of repo uids) or an "only" key (a single repo uid), and
                         optional "tries"/"nofail" keys.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            # NOTE: WebUI passes in repos here, CLI passes only:
            if isinstance(self.options, list):
                raise ValueError("options for background_reposync need to be dict!")

            repo_uids = options.get("repos", [])
            only = options.get("only", None)
            if only is not None:
                repo_uids = [only]
            nofail = options.get("nofail", len(repo_uids) > 0)

            if len(repo_uids) > 0:
                for repo_uid in repo_uids:
                    repo_obj = self.remote.api.find_repo(uid=repo_uid)
                    if repo_obj is None or isinstance(repo_obj, list):
                        self.logger.warning('"%s" is not a valid repo uid', repo_uid)
                        continue
                    self.remote.api.reposync(
                        tries=self.options.get("tries", 3),
                        repo_obj=repo_obj,
                        nofail=nofail,
                    )
            else:
                self.remote.api.reposync(
                    tries=self.options.get("tries", 3), repo_obj=None, nofail=nofail
                )

        return self.__start_task(runner, token, "reposync", "Reposync", options)

    def background_power_system(self, options: Dict[str, Any], token: str) -> str:
        """
        Power a system asynchronously in the background.

        :param options: A dict with a "systems" key (list of system uids) and a "power" key (on/off/status/reboot).
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            if isinstance(self.options, list):
                raise ValueError("options for background_power_system need to be dict!")

            for system_uid in self.options.get("systems", []):
                try:
                    system_obj = self.remote.api.find_system(uid=system_uid)
                    if system_obj is None or isinstance(system_obj, list):
                        raise ValueError(f'System with uid "{system_uid}" not found')
                    self.remote.api.power_system(
                        system_obj, self.options.get("power", "")
                    )
                except Exception as error:
                    self.logger.warning(
                        f"failed to execute power task on {str(system_uid)}, exception: {str(error)}"
                    )

        for system_uid in options.get("systems", []):
            system_obj = self.api.find_system(uid=system_uid, return_list=False)
            if system_obj is None or isinstance(system_obj, list):
                raise ValueError(f'System with uid "{system_uid}" not found')
            self.check_access(token, "power_system", system_obj)
        return self.__start_task(
            runner,
            token,
            "power",
            f"Power management ({options.get('power', '')})",
            options,
        )

    def power_system(self, system_id: str, power: str, token: str) -> bool:
        """Execute power task synchronously.

        Returns true if the operation succeeded or if the system is powered on (in case of status).
        False otherwise.

        :param token: The API-token obtained via the login() method. All
                      tasks require tokens.
        :param system_id: system handle
        :param power: power operation (on/off/status/reboot)
        """
        system_obj = self.api.find_system(uid=system_id, return_list=False)
        if system_obj is None or isinstance(system_obj, list):
            raise ValueError(f'System with uid "{system_id}" not found')
        self.check_access(token, "power_system", system_obj)
        result = self.api.power_system(system_obj, power)
        return True if result is None else result

    def background_signature_update(self, options: Dict[str, Any], token: str) -> str:
        """
        Run a signature update in the background.

        :param options: No additional parameters needed.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            self.remote.api.signature_update()

        self.check_access(token, "sigupdate")
        return self.__start_task(
            runner, token, "sigupdate", "Updating Signatures", options
        )

    def background_signature_reload(self, options: Dict[str, Any], token: str) -> str:
        """
        Run a signature reload in the background.

        :param options: No additional parameters needed.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            self.remote.api.signature_reload()

        self.check_access(token, "sigreload")
        return self.__start_task(
            runner, token, "sigreload", "Reloading Signatures", options
        )

    def background_mkloaders(self, options: Dict[str, Any], token: str) -> str:
        """
        Create the bootloaders that Cobbler uses inside its TFTP-directory and stage them in the background.

        :param options: This parameter is unused for this background task.
        :param token: The API-token obtained via the login() method.
        :return: The id of the task which was started.
        """

        def runner(self: "CobblerThread"):
            return self.api.mkloaders()

        return self.__start_task(
            runner, token, "mkloaders", "Create bootable bootloader images", options
        )

    def background_load_items(self) -> str:
        """
        Deserialize all collection items (repos, distros, menus, images, profiles, systems) into memory as a
        background task, if lazy loading of items is enabled via the ``lazy_start`` setting. If lazy loading is
        disabled, this method is a no-op and returns an empty string.

        :return: The id of the task which was started, or an empty string if lazy loading is disabled.
        """

        def runner(self: "CobblerThread"):
            item_types = [
                "repo",
                "distro",
                "menu",
                "image",
                "profile",
                "system",
            ]
            lock = self.options.get("load_items_lock", None)
            if lock is None or not isinstance(lock, threading.Semaphore):
                return

            for item_type in item_types:
                count = 0
                begin_time = time.time()
                collection = self.api.get_items(item_type)
                # "collection.py" implement the "__iter__" method, so we can just directly iterate over the items
                for item_obj in collection:
                    count += 1
                    with lock:
                        if not item_obj.inmemory:
                            item_obj.deserialize()
                if count > 0:
                    collection.inmemory = True
                    collections_types = collection.collection_types()
                    self.logger.info(
                        f"{count} {collections_types} loaded in {str(time.time() - begin_time)} seconds"
                    )

        if self.api.settings().lazy_start:
            if isinstance(self.shared_secret, int):
                raise ValueError("Shared Secret could not successfully be retrieved!")
            token = self.login("", self.shared_secret)
            return self.__start_task(runner, token, "load_items", "Loading items", {})
        return ""

    def _common_templates_refresh(
        self, objects: List[str]
    ) -> Optional[List["Template"]]:
        """
        Resolve a list of template names and/or UIDs to the corresponding :class:`~cobbler.items.template.Template`
        objects. Entries that cannot be resolved unambiguously (no match, or a match on both name and UID) are
        skipped with a log message rather than raising an error.

        :param objects: A list of strings containing template names or UIDs. A single list may contain a mix of
            names and UIDs.
        :returns: The resolved list of Template objects, or ``None`` if none of the given objects could be resolved.
        :raises TypeError: In case ``objects`` is not a list of strings.
        """
        if not (isinstance(objects, list) and all([isinstance(obj, str) for obj in objects])):  # type: ignore
            raise TypeError("objects must be a list of strings!")

        object_list: List["Template"] = []
        for obj in objects:
            search_result_name = self.api.find_template(False, False, name=obj)
            search_result_uid = self.api.find_template(False, False, uid=obj)
            if isinstance(search_result_name, list) or isinstance(
                search_result_uid, list
            ):
                self._log(
                    "Ambigous search result while searching for template! Skipping."
                )
                continue
            if search_result_name is not None and search_result_uid is not None:
                self._log(
                    "Got search result for both name and UID while searching for template! Skipping."
                )
                continue
            if search_result_name is not None:
                object_list.append(search_result_name)
            if search_result_uid is not None:
                object_list.append(search_result_uid)

        if len(object_list) == 0:
            return None

        return object_list

    def background_templates_refresh_content(
        self, options: Dict[str, Any], token: str
    ) -> str:
        """
        Calls :meth:`cobbler.api.CobblerAPI.templates_refresh_content` with the given list of templates as a background
        task.

        :param options: The dict should have a single key named ``objects``. This key should be a list of strings with
            names or UIDs of template objects. A single list may contain a mix of names and UIDs.
        :param token: The API-token obtained via the login() method.
        """

        def runner(self: "CobblerThread"):
            objects = self.options.get("objects", [])
            # pylint: disable-next=protected-access
            object_list = self.remote._common_templates_refresh(objects)
            self.api.templates_refresh_content(objects=object_list)

        return self.__start_task(
            runner,
            token,
            "templates_refresh_content",
            "Refresh in-memory content of Templates",
            options,
        )

    def templates_refresh_content(
        self, objects: List[str], token: Optional[str] = ""
    ) -> bool:
        """
        Calls :meth:`cobbler.api.CobblerAPI.templates_refresh_content` with the given list of templates.

        :param objects: A list of strings which represent the names and/or UIDs of template objects. Missing or not
            found elements are skipped.
        :param token: The API-token obtained via the login() method.
        """
        self.check_access(token, "templates_refresh_content")

        object_list = self._common_templates_refresh(objects=objects)
        self.api.templates_refresh_content(objects=object_list)
        return True

    def get_events(self, for_user: str = "") -> Dict[str, List[Union[str, float]]]:
        """
        Returns a dict(key=event id) = [ statetime, name, state, [read_by_who] ]

        :param for_user: (Optional) Filter events the user has not seen yet. If left unset, it will return all events.
        :return: A dictionary with all the events (or all filtered events).
        """
        # Check for_user not none
        if not isinstance(for_user, str):  # type: ignore
            raise TypeError('"for_user" must be of type str (may be empty str)!')

        # return only the events the user has not seen
        events_filtered: Dict[str, List[Union[str, float]]] = {}
        for event_details in self.events.values():
            if for_user in event_details.read_by_who:
                continue

            events_filtered[event_details.event_id] = list(event_details)  # type: ignore
            # If a user is given (and not already in read list), add read tag, so user won't get the event twice
            if for_user and for_user not in event_details.read_by_who:
                event_details.read_by_who.append(for_user)

        return events_filtered

    def get_event_log(self, event_id: str) -> str:
        """
        Returns the contents of a task log. Events that are not task-based do not have logs.

        :param event_id: The event-id generated by Cobbler.
        :return: The event log or a ``?``.
        """
        if not isinstance(event_id, str):  # type: ignore
            raise TypeError('"event_id" must be of type str!')
        if event_id not in self.events:
            # This ensures the event_id is valid, and we only read files we want to read.
            return "?"
        path = f"/var/log/cobbler/tasks/{event_id}.log"
        self._log(f"getting log for {event_id}")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as event_log_fd:
                data = str(event_log_fd.read())
            return data
        return "?"

    def _new_event(self, name: str) -> CobblerEvent:
        """
        Generate a new event in the in memory event list.

        :param name: The name of the event.
        """
        new_event = CobblerEvent(name=name, statetime=time.time())
        self.events[new_event.event_id] = new_event
        return new_event

    def __start_task(
        self,
        thr_obj_fn: Callable[["CobblerThread"], None],
        token: str,
        role_name: str,
        name: str,
        options: Dict[str, Any],
        on_done: Optional[Callable[["CobblerThread"], None]] = None,
    ):
        """
        Starts a new background task.

        :param thr_obj_fn: function handle to run in a background thread
        :param token: The API-token obtained via the login() method. All
                      tasks require tokens.
        :param role_name: used to check token against authn/authz layers
        :param name: display name to show in logs/events
        :param options: usually this is a single dict, containing options
        :param on_done: an optional second function handle to run after success (and only success)
        :return: a task id.
        """
        self.check_access(token, role_name)
        new_event = self._new_event(name=name)

        self._log(f"create_task({name}); event_id({new_event.event_id})")

        options["load_items_lock"] = self.load_items_lock
        thr_obj = CobblerThread(
            new_event.event_id, self, options, role_name, self.api, thr_obj_fn, on_done
        )
        thr_obj.start()
        return new_event.event_id

    def get_task_status(self, event_id: str) -> List[Union[str, float, List[str]]]:
        """
        Get the current status of the task.

        :param event_id: The unique id of the task.
        :return: The event status.
        """
        if not isinstance(event_id, str):  # type: ignore
            raise TypeError('"event_id" must be of type str!')
        if event_id not in self.events:
            raise CX("no event with that id")
        # The following works because __getitem__ is implemented.
        return list(self.events[event_id])  # type: ignore

    def last_modified_time(self, token: Optional[str] = None) -> float:
        """
        Return the time of the last modification to any object. Used to verify from a calling application that no
        Cobbler objects have changed since last check. This method is implemented in the module api under the same name.

        :param token: The API-token obtained via the login() method.
        :return: 0 if there is no file where the information required for this method is saved.
        """
        return self.api.last_modified_time()

    def ping(self) -> bool:
        """
        Deprecated method retained for backward compatibility; always returns ``True``.

        :return: Always True
        """
        return True

    def get_user_from_token(self, token: Optional[str]) -> str:
        """
        Given a token returned from login, return the username that logged in with it.

        :param token: The API-token obtained via the login() method.
        :return: The username if the token was valid.
        :raises CX: If the token supplied to the function is invalid.
        :raises ValueError: In case "token" did not fulfil the requirements to be a token.
        """
        if not CobblerXMLRPCInterface.__is_token(token):
            raise ValueError('"token" did not have the correct format or type!')
        if token not in self.token_cache:
            raise CX(f"invalid token: {token}")
        return self.token_cache[token][1]

    def _log(
        self,
        msg: str,
        token: Optional[str] = None,
        name: Optional[str] = None,
        object_id: Optional[str] = None,
        attribute: Optional[str] = None,
        debug: bool = False,
        error: bool = False,
    ):
        """
        Helper function to write data to the log file from the XMLRPC remote implementation.
        Takes various optional parameters that should be supplied when known.

        :param msg: The message to log.
        :param token: The API-token obtained via the login() method.
        :param name: The name of the object should be supplied when it is known.
        :param object_id: The object id should be supplied when it is known.
        :param attribute: Additional attributes should be supplied if known.
        :param debug: If the message logged is a debug message.
        :param error: If the message logged is an error message.
        """
        if not all(
            (isinstance(error, bool), isinstance(debug, bool), isinstance(msg, str))  # type: ignore
        ):
            return
        # add the user editing the object, if supplied
        m_user = "?"
        if token is not None:
            try:
                m_user = self.get_user_from_token(token)
            except Exception:
                # invalid or expired token?
                m_user = "???"
        msg = f"REMOTE {msg}; user({m_user})"

        if name is not None:
            if not validate_obj_name(name):
                return
            msg = f"{msg}; name({name})"

        if object_id is not None:
            if not validate_uuid(object_id):
                return
            msg = f"{msg}; object_id({object_id})"

        # add any attributes being modified, if any
        if attribute:
            if isinstance(attribute, str) and keyword.iskeyword(attribute):  # type: ignore
                return
            msg = f"{msg}; attribute({attribute})"

        # log to the correct logger
        if error:
            self.logger.error(msg)
        elif debug:
            self.logger.debug(msg)
        else:
            self.logger.info(msg)

    def __sort(
        self, data: Iterable["ITEM"], sort_field: Optional[str] = None
    ) -> List["ITEM"]:
        """
        Helper function used by the various find/search functions to return object representations in order.

        :param data: The data to sort.
        :param sort_field: If the field contained in this starts with "!" then this sorts backwards.
        :return: The data sorted by the ``sort_field``.
        """
        sort_fields = ["name"]
        sort_rev = False
        if sort_field is not None:
            if sort_field.startswith("!"):
                sort_field = sort_field[1:]
                sort_rev = True
            sort_fields.insert(0, sort_field)
        # "uid" is a tie-breaker: without it, two items tying on every requested field (e.g. NetworkInterfaces sharing
        # a name, which is only unique per-system) fall through to comparing ITEM objects directly, raising TypeError.
        sort_fields.append("uid")
        sortdata = [(x.sort_key(sort_fields), x) for x in data]
        if sort_rev:
            sortdata.sort(reverse=True)
        else:
            sortdata.sort()
        return [x for (_, x) in sortdata]

    def __paginate(
        self,
        data: Sequence["ITEM"],
        page: int = 1,
        items_per_page: int = 25,
        token: Optional[str] = None,
    ) -> Tuple[Sequence["ITEM"], Dict[str, Union[List[int], int]]]:
        """
        Helper function to support returning parts of a selection, for example, for use in a web app where only a part
        of the results are to be presented on each screen.

        :param data: The data to paginate.
        :param page: The page to show.
        :param items_per_page: The number of items per page.
        :param token: The API-token obtained via the login() method.
        :return: The paginated items.
        """
        default_page = 1
        default_items_per_page = 25

        try:
            page = int(page)
            if page < 1:
                page = default_page
        except Exception:
            page = default_page
        try:
            items_per_page = int(items_per_page)
            if items_per_page <= 0:
                items_per_page = default_items_per_page
        except Exception:
            items_per_page = default_items_per_page

        num_items = len(data)
        num_pages = ((num_items - 1) // items_per_page) + 1
        if num_pages == 0:
            num_pages = 1
        if page > num_pages:
            page = num_pages
        start_item = items_per_page * (page - 1)
        end_item = start_item + items_per_page
        if start_item > num_items:
            start_item = num_items - 1
        if end_item > num_items:
            end_item = num_items
        data = data[start_item:end_item]

        if page > 1:
            prev_page = page - 1
        else:
            prev_page = -1
        if page < num_pages:
            next_page = page + 1
        else:
            next_page = -1

        return (
            data,
            {
                "page": page,
                "prev_page": prev_page,
                "next_page": next_page,
                "pages": list(range(1, num_pages + 1)),
                "num_pages": num_pages,
                "num_items": num_items,
                "start_item": start_item,
                "end_item": end_item,
                "items_per_page": items_per_page,
                "items_per_page_list": [10, 20, 50, 100, 200, 500],
            },
        )

    def __get_object(self, object_id: str, token: Optional[str] = None) -> "BaseItem":
        """
        Helper function. Given an object id, return the actual object.

        :param object_id: The id for the object to retrieve.
        :return: The item to the corresponding id.
        """
        if (
            token
            and token in self.transactions
            and object_id in self.transactions[token]
        ):
            _, obj, removed, _, _, _, _, _ = self.transactions[token][object_id]
            if removed:
                raise ValueError("Object has been deleted in current transaction!")
            return obj
        if object_id in self.unsaved_items:
            return self.unsaved_items[object_id][1]
        obj = self.api.find_items("", criteria={"uid": object_id}, return_list=False)  # type: ignore
        if obj is None or isinstance(obj, list):
            raise ValueError("Object not found or ambigous match!")
        return obj

    def __get_live_object_for_auth(self, object_id: str) -> Optional["BaseItem"]:
        """
        Helper function. Resolve an object id straight to its live, persisted object, bypassing
        any transaction-staged clone or not-yet-saved object that ``__get_object()`` would
        otherwise prefer.

        Used exclusively for authorization checks: ``__get_object()`` prefers an already-staged
        transaction clone over the live object once one exists for a given ``(token, object_id)``,
        so authorizing against whatever it returns would mean every call after the first one in a
        still-open transaction checks access against state captured at that first call, not
        current live state (e.g. a live ownership change made after staging).

        :param object_id: The id for the object to resolve.
        :return: The live object, or ``None`` if there is no persisted object yet (e.g. a
                 brand-new item created but not yet saved) - callers should fall back to whatever
                 ``__get_object()`` returned in that case.
        """
        obj = self.api.find_items("", criteria={"uid": object_id}, return_list=False)  # type: ignore
        if obj is None or isinstance(obj, list):
            return None
        return obj

    def __resolve_optional_uid(
        self, find_method: Callable[..., Any], uid: Optional[str]
    ) -> Optional[Any]:
        """
        Helper function. Resolve an optional uid to its object via the given collection-specific find method,
        returning None if the uid is None or no unambiguous match was found.

        :param find_method: One of the ``self.api.find_<type>`` methods.
        :param uid: The id to resolve, or None.
        :return: The resolved object, or None.
        """
        if uid is None:
            return None
        result = find_method(uid=uid)
        return None if isinstance(result, list) else result

    def get_item_resolved_value(
        self, item_uuid: str, attribute: List[str]
    ) -> Union[str, int, float, List[Any], Dict[Any, Any]]:
        """
        .. seealso:: Logically identical to :func:`~cobbler.api.CobblerAPI.get_item_resolved_value`

        .. note:: Unlike ``get_item``/``modify_item``/etc., this does not resolve ``item_uuid`` through
                  ``__get_object`` and therefore does not see transaction-local or not-yet-saved items. That
                  resolution happens inside ``CobblerAPI.get_item_resolved_value``, a public, uuid-based entry point
                  meant for any Python caller, not just this XML-RPC session -- it cannot be made aware of this
                  class's transaction/``unsaved_items`` cache without leaking that XML-RPC-only concept into the
                  general Python API.
        """
        self._log(
            f"get_item_resolved_value({item_uuid})", attribute=".".join(attribute)
        )
        return_value: Optional[
            Union[str, int, float, enums.ConvertableEnum, List[Any], Dict[Any, Any]]
        ] = self.api.get_item_resolved_value(item_uuid, attribute)
        if return_value is None:
            self._log(
                f"get_item_resolved_value({item_uuid}): returned None",
                attribute=".".join(attribute),
            )
            raise ValueError(
                f'None is not a valid value for the resolved attribute "{attribute}". Please fix the item(s) '
                f'starting at uuid "{item_uuid}"'
            )
        if isinstance(return_value, enums.ConvertableEnum):
            return return_value.value
        if isinstance(
            return_value,
            (
                enums.DHCP,
                enums.NetworkInterfaceType,
                enums.BaudRates,
                item.BootableItem,
            ),
        ):
            return return_value.name
        if isinstance(return_value, dict):
            if (
                attribute[0] == "interfaces"
                and len(return_value) > 0
                and all(
                    isinstance(value, network_interface.NetworkInterface)
                    for value in return_value.values()
                )
            ):
                interface_return_value: Dict[Any, Any] = {}
                for interface_name in return_value:
                    interface_return_value[interface_name] = return_value[
                        interface_name
                    ].to_dict(resolved=True)
                return interface_return_value
            return self.xmlrpc_hacks(return_value)
        if isinstance(return_value, options_base.ItemOption):
            return self.xmlrpc_hacks(return_value.to_dict(resolved=True))

        if not isinstance(  # type: ignore
            return_value, (str, int, float, bool, tuple, bytes, bytearray, dict, list)
        ):
            self._log(
                f"get_item_resolved_value({item_uuid}): Cannot return XML-RPC compliant type. Please add a case to"
                f' convert type "{type(return_value)}" to an XML-RPC compliant type!'
            )
            raise ValueError(
                "Cannot return XML-RPC compliant type. See logs for more information!"
            )
        return return_value

    def set_item_resolved_value(
        self,
        item_uuid: str,
        attribute: List[str],
        value: Any,
        token: Optional[str] = None,
    ) -> bool:
        """
        .. seealso:: Logically identical to :func:`~cobbler.api.CobblerAPI.set_item_resolved_value`

        .. note:: See the note on ``get_item_resolved_value`` above -- this does not resolve ``item_uuid`` through
                  ``__get_object`` for the same reason.
        """
        self._log(
            f"get_item_resolved_value({item_uuid})", attribute=".".join(attribute)
        )
        # Duplicated logic to check from api.py method, but we require this to check the access of the user.
        if not validate_uuid(item_uuid):
            raise ValueError("The given uuid did not have the correct format!")
        obj = self.api.find_items(
            "", {"uid": item_uuid}, return_list=False, no_errors=True
        )
        if obj is None or isinstance(obj, list):
            raise ValueError(f'Item with item_uuid "{item_uuid}" did not exist!')
        self.check_access(token, f"modify_{obj.COLLECTION_TYPE}", obj, attribute)
        self.api.set_item_resolved_value(item_uuid, attribute, value)
        return True

    def get_item(
        self,
        what: str,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
    ):
        """
        Returns a dict describing a given object.
        Note that this requires an item handle (object id), not the name of the item. Callers that only know the name
        of an item have to retrieve a handle via ``get_item_handle`` or the type specific ``get_<type>_handle`` first.

        :param what: "distro", "profile", "system", "image", "repo", etc
        :param object_id: The id of the object which shall be retrieved.
        :param flatten: reduce dicts to string representations (True/False)
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :return: The item or None.
        """
        self._log(f"get_item({what})", object_id=object_id, token=token)
        try:
            requested_item = self.__get_object(object_id, token=token)
        except ValueError:
            return self.xmlrpc_hacks(None)
        requested_item_dict = requested_item.to_dict(resolved=resolved)
        if flatten:
            requested_item_dict = utils.flatten(requested_item_dict)  # type: ignore[arg-type,assignment]
        return self.xmlrpc_hacks(requested_item_dict)

    def get_distro(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a distribution.

        :param object_id: The id of the distribution to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "distro", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_profile(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a profile.

        :param object_id: The id of the profile to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "profile", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_system(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a system.

        :param object_id: The id of the system to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "system", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_repo(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a repository.

        :param object_id: The id of the repository to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "repo", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_image(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get an image.

        :param object_id: The id of the image to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "image", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_menu(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a menu.

        :param object_id: The id of the menu to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "menu", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_network_interface(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a network interface.

        :param object_id: The id of the network interface to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "network_interface",
            object_id,
            flatten=flatten,
            resolved=resolved,
            token=token,
        )

    def get_template(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a template.

        :param object_id: The id of the template to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "template", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_distro_group(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a distro group.

        :param object_id: The id of the distro group to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "distro_group", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_profile_group(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a profile group.

        :param object_id: The id of the profile group to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "profile_group",
            object_id,
            flatten=flatten,
            resolved=resolved,
            token=token,
        )

    def get_system_group(
        self,
        object_id: str,
        flatten: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        Get a system group.

        :param object_id: The id of the system group to get.
        :param flatten: If the item should be flattened.
        :param resolved: If this is True, Cobbler will resolve the values to its final form, rather than give you the
                         objects raw value.
        :param token: The API-token obtained via the login() method.
        :param rest: Not used with this method currently.
        :return: The item or None.
        """
        return self.get_item(
            "system_group", object_id, flatten=flatten, resolved=resolved, token=token
        )

    def get_template_content(self, uid: str, token: Optional[str] = None) -> str:
        """
        Search for the given object and return the content of the template. Call
        :meth:`~cobbler.remote.CobblerXMLRPCInterface.templates_refresh_content` or
        :meth:`~cobbler.remote.CobblerXMLRPCInterface.background_templates_refresh_content` to refresh the content if
        something has changes that the in-memory representation isn't showing.

        :param uid: The UID of the desired template.
        :param token: The API-token obtained via the login() method.
        :returns: The content of the autoinstallation template that is currently available in-memory.
        """
        if not isinstance(uid, str) or not isinstance(token, str):  # type: ignore[reportUnnecessaryComparison]
            raise ValueError("uid and token must be of type str!")

        target_obj: "Template" = self.__get_object(uid, token=token)  # type: ignore
        return target_obj.content

    def get_items(self, what: str) -> List[Dict[str, Any]]:
        """
        Individual list elements are the same for get_item.

        :param what: is the name of a Cobbler object type, as described for get_item.
        :return: This returns a list of dicts.
        """
        items = [x.to_dict() for x in self.api.get_items(what)]
        return self.xmlrpc_hacks(items)  # type: ignore

    def get_item_names(self, what: str) -> List[str]:
        """
        This is just like get_items, but transmits less data.

        :param what: is the name of a Cobbler object type, as described for get_item.
        :return: Returns a list of object names (keys) for the given object type.
        """
        return [x.name for x in self.api.get_items(what)]

    def get_distros(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all distributions.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list with all distros.
        """
        return self.get_items("distro")

    def get_profiles(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all profiles.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list with all profiles.
        """
        return self.get_items("profile")

    def get_systems(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all Systems.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all systems.
        """
        return self.get_items("system")

    def get_repos(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all repositories.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all repositories.
        """
        return self.get_items("repo")

    def get_images(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all images.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all images.
        """
        return self.get_items("image")

    def get_menus(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all menus.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all menus.
        """
        return self.get_items("menu")

    def get_network_interfaces(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all network interfaces.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all network interfaces.
        """
        return self.get_items("network_interface")

    def get_templates(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all templates.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all templates.
        """
        return self.get_items("template")

    def get_distro_groups(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all distro groups.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all distro groups.
        """
        return self.get_items("distro_group")

    def get_profile_groups(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all profile groups.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all profile groups.
        """
        return self.get_items("profile_group")

    def get_system_groups(
        self,
        page: Any = None,
        results_per_page: Any = None,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Dict[str, Any]]:
        """
        This returns all system groups.

        :param page: This parameter is not used currently.
        :param results_per_page: This parameter is not used currently.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: The list of all system groups.
        """
        return self.get_items("system_group")

    def find_items(
        self,
        what: str,
        criteria: Optional[Dict[str, Any]] = None,
        sort_field: Optional[str] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """Works like get_items but also accepts criteria as a dict to search on.

        Example: ``{ "name" : "*.example.org" }``

        Wildcards work as described by 'pydoc fnmatch'.

        :param what: The object type to find.
        :param criteria: The criteria an item needs to match.
        :param sort_field: The field to sort the results after.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :returns: A list of dicts.
        """
        if criteria is None:
            criteria = {}
        # self._log("find_items(%s); criteria(%s); sort(%s)" % (what, criteria, sort_field))
        items = self.api.find_items(what, criteria=criteria)
        if items is None:
            return []
        items = self.__sort(items, sort_field)  # type: ignore
        if not expand:
            items = [x.name for x in items]  # type: ignore
        else:
            items = [x.to_dict(resolved=resolved) for x in items]  # type: ignore
        return self.xmlrpc_hacks(items)  # type: ignore

    def find_distro(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a distro matching certain criteria.

        :param criteria: The criteria a distribution needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All distributions which have matched the criteria.
        """
        return self.find_items("distro", criteria, expand=expand, resolved=resolved)

    def find_profile(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a profile matching certain criteria.

        :param criteria: The criteria a profile needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All profiles which have matched the criteria.
        """
        return self.find_items("profile", criteria, expand=expand, resolved=resolved)

    def find_system(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a system matching certain criteria.

        :param criteria: The criteria a system needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All systems which have matched the criteria.
        """
        return self.find_items("system", criteria, expand=expand, resolved=resolved)

    def find_repo(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a repository matching certain criteria.

        :param criteria: The criteria a repository needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All repositories which have matched the criteria.
        """
        return self.find_items("repo", criteria, expand=expand, resolved=resolved)

    def find_image(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find an image matching certain criteria.

        :param criteria: The criteria an image needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All images which have matched the criteria.
        """
        return self.find_items("image", criteria, expand=expand, resolved=resolved)

    def find_menu(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a menu matching certain criteria.

        :param criteria: The criteria a menu needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All menus which have matched the criteria.
        """
        return self.find_items("menu", criteria, expand=expand, resolved=resolved)

    def find_network_interface(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a network interface matching certain criteria.

        :param criteria: The criteria a network interface needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All network interfaces which have matched the criteria.
        """
        return self.find_items(
            "network_interface", criteria, expand=expand, resolved=resolved
        )

    def find_template(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a template matching certain criteria.

        :param criteria: The criteria a template needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All templates which have matched the criteria.
        """
        return self.find_items("template", criteria, expand=expand, resolved=resolved)

    def find_distro_group(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a distro group matching certain criteria.

        :param criteria: The criteria a distro group needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All distro groups which have matched the criteria.
        """
        return self.find_items(
            "distro_group", criteria, expand=expand, resolved=resolved
        )

    def find_profile_group(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a profile group matching certain criteria.

        :param criteria: The criteria a profile group needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All profile groups which have matched the criteria.
        """
        return self.find_items(
            "profile_group", criteria, expand=expand, resolved=resolved
        )

    def find_system_group(
        self,
        criteria: Optional[Dict[str, Any]] = None,
        expand: bool = False,
        resolved: bool = False,
        token: Optional[str] = None,
        **rest: Any,
    ) -> List[Any]:
        """
        Find a system group matching certain criteria.

        :param criteria: The criteria a system group needs to match.
        :param expand: Not only get the names but also the complete object in form of a dict.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is not used currently.
        :return: All system groups which have matched the criteria.
        """
        return self.find_items(
            "system_group", criteria, expand=expand, resolved=resolved
        )

    def find_items_paged(
        self,
        what: str,
        criteria: Optional[Dict[str, Any]] = None,
        sort_field: Optional[str] = None,
        page: int = 1,
        items_per_page: int = 25,
        resolved: bool = False,
        token: Optional[str] = None,
    ):
        """
        Returns a list of dicts as with find_items but additionally supports returning just a portion of the total
        list, for instance in supporting a web app that wants to show a limited amount of items per page.

        :param what: The object type to find.
        :param criteria: The criteria the items need to match.
        :param sort_field: The field to sort the results after.
        :param page: The page to return
        :param items_per_page: The number of items per page.
        :param resolved: This only has an effect when ``expand = True``. It returns the resolved representation of the
                         object instead of the raw data.
        :param token: The API-token obtained via the login() method.
        :return: The found items.
        """
        self._log(
            f"find_items_paged({what}); criteria({criteria}); sort({sort_field})",
            token=token,
        )
        items: Iterable["BaseItem"]
        if criteria is None:
            items = self.api.get_items(what)
        else:
            items = self.api.find_items(what, criteria=criteria)  # type: ignore[assignment]
        items = self.__sort(items, sort_field)  # type: ignore
        items, pageinfo = self.__paginate(items, page, items_per_page)  # type: ignore
        items = [x.to_dict(resolved=resolved) for x in items]  # type: ignore
        return self.xmlrpc_hacks({"items": items, "pageinfo": pageinfo})

    def has_item(self, what: str, name: str, token: Optional[str] = None):
        """
        Returns True if a given collection has an item with a given name, otherwise returns False.

        :param what: The collection to search through.
        :param name: The name of the item.
        :param token: The API-token obtained via the login() method.
        :return: True if item was found, otherwise False.
        """
        self._log(f"has_item({what})", token=token, name=name)
        try:
            self.__get_object(self.get_item_handle(what, name))
        except ValueError:
            return False
        return True

    def get_item_handle(self, what: str, name: str, token: Optional[str] = None) -> str:
        """
        Given the name of an object (or other search parameters), return a reference (object id) that can be used with
        ``modify_*``, ``save_*``, ``rename_*`` or ``remove_*`` functions to manipulate that object.

        :param what: The collection where the item is living in.
        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the transaction-local view of
            the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        if not validate_obj_type(what):
            raise CX("invalid object type")
        if not validate_obj_name(name):
            raise CX("invalid object name")

        if token in self.transactions:
            for handle, (iwhat, item_obj, deleted, _, _, _, _, _) in self.transactions[
                token
            ].items():
                if iwhat == what and item_obj.name == name:
                    if deleted:
                        return self.xmlrpc_hacks(None)  # type: ignore
                    else:
                        return handle

        found_saved = self.api.find_items(
            what, criteria={"name": name}, return_list=True
        )
        if len(found_saved) > 1:  # type: ignore
            raise CX("ambiguous match for given collection and name")
        elif len(found_saved) == 1:  # type: ignore
            return found_saved[0].uid  # type: ignore
        # Check if in cache
        for unsaved_item_tuple in self.unsaved_items.values():
            if (
                unsaved_item_tuple.item.name == name
                and unsaved_item_tuple.item.TYPE_NAME == what
            ):
                return unsaved_item_tuple.item.uid
        return self.xmlrpc_hacks(None)  # type: ignore

    def get_distro_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a distribution which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("distro", name, token)

    def get_profile_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a profile which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("profile", name, token)

    def get_system_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a system which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("system", name, token)

    def get_repo_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a repository which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("repo", name, token)

    def get_image_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for an image which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("image", name, token)

    def get_menu_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a menu which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("menu", name, token)

    def get_network_interface_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a network interface which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("network_interface", name, token)

    def get_template_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a template which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("template", name, token)

    def get_distro_group_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a distro group which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("distro_group", name, token)

    def get_profile_group_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a profile group which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("profile_group", name, token)

    def get_system_group_handle(self, name: str, token: Optional[str] = None):
        """
        Get a handle for a system group which allows you to use the functions ``modify_*``,
        ``save_*``, ``rename_*`` or ``remove_*`` to manipulate it.

        :param name: The name of the item.
        :param token: If supplied and part of an open transaction, resolves against the
            transaction-local view of the item instead of the persisted collection.
        :return: The handle of the desired object.
        """
        return self.get_item_handle("system_group", name, token)

    def _transaction_get_modified(self, token: str, obj: "InheritableItem"):
        """
        If there is a modified version of the obj in current transaction, return it
        """
        if token in self.transactions:
            handle = obj.uid
            if handle in self.transactions[token]:
                _, item, deleted, _, _, _, _, _ = self.transactions[token][handle]
                if deleted:
                    return None
                return item
        return obj

    def _transaction_children(self, token: str, item: "InheritableItem") -> List[Any]:
        """
        The list of children of the same type, according to the current transaction

        """
        results: List["InheritableItem"] = []
        list_items = self.api.get_items(item.COLLECTION_TYPE)
        for obj in list_items:
            tr_obj = self._transaction_get_modified(token, cast(InheritableItem, obj))

            if tr_obj is None:
                continue
            if tr_obj.get_parent == item.name:
                results.append(tr_obj)
        return results

    def _transaction_tree_walk(self, token: str, item: "InheritableItem") -> List[Any]:
        """
        Get all children related by parent/child relationship, according to the current transaction

        :return: The list of children objects.
        """
        results: List["InheritableItem"] = []
        for child in self._transaction_children(token, item):
            results.append(child)
            results.extend(self._transaction_tree_walk(token, child))

        return results

    def _transaction_descendants(
        self, token: str, item: "InheritableItem"
    ) -> List["InheritableItem"]:
        """
        Get objects that depend on this object, i.e. those that would be affected by a cascading delete, etc.
        according to the current transaction
        """
        # The same-type parent/child tree walk (e.g. a profile's own sub-profiles) only applies to
        # InheritableItem subtypes -- plain BaseItem types reachable via TYPE_DEPENDENCIES (e.g.
        # NetworkInterface, Template) have no ".get_parent" property at all and are always leaves in
        # this model (their own TYPE_DEPENDENCIES entry is empty), so skip the walk for them instead
        # of crashing on the missing attribute.
        childs = (
            self._transaction_tree_walk(token, item)
            if isinstance(item, InheritableItem)  # type: ignore
            else []
        )
        results = set(childs)
        childs.append(item)
        for child in childs:
            for item_type in InheritableItem.TYPE_DEPENDENCIES[child.COLLECTION_TYPE]:
                dep_type_items = cast(
                    List["InheritableItem"],
                    self.api.find_items(
                        item_type.dependant_item_type,
                        {item_type.dependant_type_attribute: child.uid},
                    ),
                )
                for dep_item in dep_type_items:
                    dep_item = self._transaction_get_modified(token, dep_item)
                    if not dep_item:
                        continue
                    # The dependant-reference property's shape varies by item type: some
                    # (e.g. Profile.distro) resolve and return the referenced BaseItem, while
                    # others (e.g. System.profile) return the raw uid string, and ItemGroup.members
                    # returns a list of member uid strings. Normalize all three to a uid comparison
                    # instead of assuming a resolved object with a ".uid" attribute.
                    dependant_value = getattr(dep_item, item_type[1])
                    if isinstance(dependant_value, list):
                        is_dependant = child.uid in dependant_value
                    elif isinstance(dependant_value, str):
                        is_dependant = dependant_value == child.uid
                    elif dependant_value is not None:
                        is_dependant = dependant_value.uid == child.uid
                    else:
                        is_dependant = False
                    if not is_dependant:
                        continue
                    results.add(dep_item)
                    results.update(self._transaction_descendants(token, dep_item))
        return list(results)

    def remove_item(
        self, what: str, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes an item from a collection.
        Note that this requires an item handle (object id), not the name of the item. Callers that only know the name
        of an item have to retrieve a handle via ``get_item_handle`` or the type specific ``get_<type>_handle`` first.

        :param what: The item type of the item to remove.
        :param object_id: The id of the object which shall be removed.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        self._log(
            f"remove_item ({what}, recursive={recursive})",
            object_id=object_id,
            token=token,
        )
        try:
            obj = cast(InheritableItem, self.__get_object(object_id, token))
        except ValueError:
            return False
        # Authorize against live state, not a possibly-stale transaction clone (G-01b): only a
        # repeat call on an object already staged earlier in this transaction could have gotten a
        # clone back from __get_object() above, so only re-resolve the live object in that case -
        # outside that narrow window __get_object() already returned the live object directly, and
        # a second, type-agnostic lookup here would be pure waste on every remove_item() call.
        live_obj = None
        if (
            token
            and token in self.transactions
            and object_id in self.transactions[token]
        ):
            live_obj = self.__get_live_object_for_auth(object_id)
        self.check_access(token, f"remove_{what}", live_obj or obj)
        if token in self.transactions:
            # If this object_id has no counterpart in the real, persisted collection, it was
            # created (new_item + save_item) entirely within this still-open transaction - save_item
            # never actually inserts a transaction-tracked object into the real collection, only
            # commit does. Recording a removal TransactionTuple for it would make add_remove_items
            # try to remove something that was never really added, at commit time. Instead, simply
            # drop the pending "add" entry, exactly like rename_item already does for the equivalent
            # case (renaming an item created earlier in the same transaction).
            persisted_obj = (
                live_obj
                if live_obj is not None
                else self.api.find_items(
                    what, criteria={"uid": object_id}, return_list=False
                )
            )
            if persisted_obj is None:
                if object_id in self.transactions[token]:
                    del self.transactions[token][object_id]
            else:
                self.transactions[token][object_id] = TransactionTuple(
                    what, obj, True, obj.mtime, obj.uid, [], f"remove_{what}", None
                )
            if recursive:
                for k in self._transaction_descendants(token, obj):
                    self.transactions[token][k.uid] = TransactionTuple(
                        k.COLLECTION_TYPE,
                        k,
                        True,
                        k.mtime,
                        k.uid,
                        [],
                        f"remove_{k.COLLECTION_TYPE}",
                        None,
                    )

            return True
        if object_id in self.unsaved_items:
            self.unsaved_items.pop(object_id)
            return True
        self.api.remove_item(
            what, obj, delete=True, with_triggers=True, recursive=recursive
        )
        return True

    def remove_distro(self, object_id: str, token: str, recursive: bool = True) -> bool:
        """
        Deletes a distribution from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("distro", object_id, token, recursive)

    def remove_profile(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a profile from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("profile", object_id, token, recursive)

    def remove_system(self, object_id: str, token: str, recursive: bool = True) -> bool:
        """
        Deletes a system from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("system", object_id, token, recursive)

    def remove_repo(self, object_id: str, token: str, recursive: bool = True) -> bool:
        """
        Deletes a repository from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("repo", object_id, token, recursive)

    def remove_image(self, object_id: str, token: str, recursive: bool = True) -> bool:
        """
        Deletes an image from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("image", object_id, token, recursive)

    def remove_menu(self, object_id: str, token: str, recursive: bool = True) -> bool:
        """
        Deletes a menu from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("menu", object_id, token, recursive)

    def remove_network_interface(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a network interface from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("network_interface", object_id, token, recursive)

    def remove_template(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a template from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("template", object_id, token, recursive)

    def remove_distro_group(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a distro group from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("distro_group", object_id, token, recursive)

    def remove_profile_group(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a profile group from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("profile_group", object_id, token, recursive)

    def remove_system_group(
        self, object_id: str, token: str, recursive: bool = True
    ) -> bool:
        """
        Deletes a system group from Cobbler.

        :param object_id: The id of the item to remove.
        :param token: The API-token obtained via the login() method.
        :param recursive: If items which are depending on this one should be erased too.
        :return: True if the action was successful.
        """
        return self.remove_item("system_group", object_id, token, recursive)

    def copy_item(
        self, what: str, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Creates a new object that matches an existing object, as specified by an id.

        :param what: The item type which should be copied.
        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        self._log(f"copy_item({what})", object_id=object_id, token=token)
        obj = self.__get_object(object_id, token)
        # See the equivalent comment in remove_item(): only re-resolve the live object for
        # authorization when a repeat call could have gotten a stale clone back from
        # __get_object() above (G-01b) - otherwise it already returned the live object directly.
        live_obj = None
        if (
            token
            and token in self.transactions
            and object_id in self.transactions[token]
        ):
            live_obj = self.__get_live_object_for_auth(object_id)
        self.check_access(token, f"copy_{what}", live_obj or obj)
        if token in self.transactions:
            obj_copy = cast(InheritableItem, obj.make_clone())
            obj_copy.name = newname
            self.transactions[token][obj_copy.uid] = TransactionTuple(
                what, obj_copy, False, 0.0, "", [], f"copy_{what}", object_id
            )
            return True

        target_obj = self.api.find_items(
            what, criteria={"uid": object_id}, return_list=False
        )
        if target_obj is None or isinstance(target_obj, list):
            raise ValueError(f'Item with id "{object_id}" not found.')
        self.api.copy_item(what, target_obj, newname)
        return True

    def copy_distro(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a distribution and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("distro", object_id, newname, token)

    def copy_profile(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a profile and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("profile", object_id, newname, token)

    def copy_system(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a system and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("system", object_id, newname, token)

    def copy_repo(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a repository and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("repo", object_id, newname, token)

    def copy_image(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies an image and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("image", object_id, newname, token)

    def copy_menu(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a menu and rename it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("menu", object_id, newname, token)

    def copy_network_interface(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a network interface and rename it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("network_interface", object_id, newname, token)

    def copy_template(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a template and rename it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("template", object_id, newname, token)

    def copy_distro_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a distro group and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("distro_group", object_id, newname, token)

    def copy_profile_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a profile group and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("profile_group", object_id, newname, token)

    def copy_system_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Copies a system group and renames it afterwards.

        :param object_id: The object id of the item in question.
        :param newname: The new name for the copied object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.copy_item("system_group", object_id, newname, token)

    def rename_item(
        self, what: str, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames an object specified by object_id to a new name.

        :param what: The type of object which shall be renamed to a new name.
        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        self._log(f"rename_item({what})", object_id=object_id, token=token)
        if token is None:
            raise ValueError('"token" must be provided to rename an item!')
        obj = self.__get_object(object_id, token)
        # See the equivalent comment in remove_item(): only re-resolve the live object for
        # authorization when a repeat call could have gotten a stale clone back from
        # __get_object() above (G-01b) - otherwise it already returned the live object directly.
        live_obj = None
        if (
            token
            and token in self.transactions
            and object_id in self.transactions[token]
        ):
            live_obj = self.__get_live_object_for_auth(object_id)
        self.check_access(token, f"modify_{what}", live_obj or obj)
        if token in self.transactions:
            # Conceptually a rename preserves identity (same uid), unlike copy_item() which must
            # produce a new, distinct one - matching the non-transactional Collection.rename(),
            # which only ever does `ref.name = newname` in place. BUT a keep_uid=True clone cannot
            # be used to represent that here: the "name" property setter
            # (base_item.py's `name.setter`) unconditionally calls
            # `self.api.get_items(...).update_index_value(self, "name", old_name, new_name)` on
            # ANY object whose `.name` is set, even one that was never added to any collection -
            # and since a keep_uid clone shares its uid with the live object, that call corrupts
            # the live collection's shared name index the moment the clone's name changes, making
            # the still-unrenamed live object unfindable by its real, current name before this
            # transaction ever commits. (Confirmed pre-existing and not specific to transactions:
            # the same corruption reproduces via the classic, non-transaction modify_item() path -
            # `modify_profile(id, ["name"], newname, token)` alone, with no save_item() call,
            # already breaks find_profile() by the old name. Out of scope to fix here.) So, same
            # as copy_item(), stage the rename under a fresh uid and track source_uid so
            # transaction_commit() can still re-authorize against the live source object.
            obj_copy = cast(InheritableItem, obj.make_clone())
            obj_copy.name = newname
            # If object_id is itself only transaction-local (a not-yet-persisted copy, or an
            # earlier rename step in this same transaction), its own entry won't survive past the
            # "drop the pending add" branch below once superseded by this new uid - so trace back
            # to ITS source_uid (the true, ultimately-persisted ancestor) instead of pointing at
            # an intermediate uid that is about to stop existing anywhere, persisted or staged. A
            # brand-new item (via new_item(), never persisted at all - identifiable by its own
            # TransactionTuple.uid being empty, the same "no base_id" marker add_remove_items()
            # itself relies on) has no live ancestor whatsoever, so source_uid stays None for it,
            # same as new_item()'s own entry.
            existing_source = self.transactions[token].get(object_id)
            if existing_source is not None and existing_source.source_uid is not None:
                effective_source_uid = existing_source.source_uid
            elif existing_source is not None and not existing_source.uid:
                effective_source_uid = None
            else:
                effective_source_uid = object_id
            self.transactions[token][obj_copy.uid] = TransactionTuple(
                what,
                obj_copy,
                False,
                0.0,
                "",
                [],
                f"modify_{what}",
                effective_source_uid,
            )

            saved_obj = (
                live_obj
                if live_obj is not None
                else self.api.find_items(
                    what, criteria={"uid": object_id}, return_list=False
                )
            )
            if saved_obj is not None:
                self.transactions[token][object_id] = TransactionTuple(
                    what,
                    cast(InheritableItem, saved_obj),
                    True,
                    cast(InheritableItem, saved_obj).mtime,
                    cast(InheritableItem, saved_obj).uid,
                    [],
                    f"remove_{what}",
                    None,
                )
            else:
                del self.transactions[token][object_id]
            return True

        target_obj = self.api.find_items(
            what, criteria={"uid": object_id}, return_list=False
        )
        if target_obj is None or isinstance(target_obj, list):
            raise ValueError(f'Item with id "{object_id}" not found!')
        self.api.rename_item(what, target_obj, newname)
        return True

    def rename_distro(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a distribution specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("distro", object_id, newname, token)

    def rename_profile(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a profile specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("profile", object_id, newname, token)

    def rename_system(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a system specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("system", object_id, newname, token)

    def rename_repo(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a repository specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("repo", object_id, newname, token)

    def rename_image(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames an image specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("image", object_id, newname, token)

    def rename_menu(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a menu specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("menu", object_id, newname, token)

    def rename_network_interface(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a network interface specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("network_interface", object_id, newname, token)

    def rename_template(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a template specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("template", object_id, newname, token)

    def rename_distro_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a distro group specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("distro_group", object_id, newname, token)

    def rename_profile_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a profile group specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("profile_group", object_id, newname, token)

    def rename_system_group(
        self, object_id: str, newname: str, token: Optional[str] = None
    ) -> bool:
        """
        Renames a system group specified by object_id to a new name.

        :param object_id: The id which refers to the object.
        :param newname: The new name for the object.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.rename_item("system_group", object_id, newname, token)

    def new_item(
        self, what: str, token: str, is_subobject: bool = False, **kwargs: Any
    ) -> str:
        """Creates a new (unconfigured) object, returning an object handle that can be used.

        Creates a new (unconfigured) object, returning an object handle that can be used with ``modify_*`` methods and
        then finally ``save_*`` methods. The handle only exists in memory until saved.

        :param what: specifies the type of object, e.g. ``distro``, ``profile``, ``system``, ``repo``, ``image``,
                     ``menu``, ``network_interface``, ``template``, ``distro_group``, ``profile_group`` or
                     ``system_group``.
        :param token: The API-token obtained via the login() method.
        :param is_subobject: If the object is a subobject of an already existing object or not.
        :return: The object id for the newly created object.
        """
        self._log(f"new_item({what})", token=token)
        self.check_access(token, f"new_{what}")
        new_item = self.api.new_item(what, is_subobject, **kwargs)
        if token in self.transactions:
            self.transactions[token][new_item.uid] = TransactionTuple(
                what, new_item, False, 0.0, "", [], f"new_{what}", None
            )
            return new_item.uid
        self.unsaved_items[new_item.uid] = UnsavedItemsTuple(time.time(), new_item)
        return new_item.uid

    def new_distro(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("distro", token)

    def new_profile(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("profile", token)

    def new_subprofile(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("profile", token, is_subobject=True)

    def new_system(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("system", token)

    def new_repo(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("repo", token)

    def new_image(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("image", token)

    def new_menu(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("menu", token)

    def new_network_interface(self, system_uid: str, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :param system_uid: The UID of the system to attach the network interface to.
        :return: The object id for the newly created object.
        """
        return self.new_item("network_interface", token, system_uid=system_uid)

    def new_template(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("template", token)

    def new_distro_group(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("distro_group", token)

    def new_profile_group(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("profile_group", token)

    def new_system_group(self, token: str) -> str:
        """
        See ``new_item()``.

        :param token: The API-token obtained via the login() method.
        :return: The object id for the newly created object.
        """
        return self.new_item("system_group", token)

    def __get_raw_value(self, obj: Any, attribute_path: List[str]) -> Any:
        """
        Retrieve the value from a given object that can be deeply nested.

        :param obj: The object to retrieve the attribute from.
        :param attribute_path: The list of strings which represent the attributes that are retrieved.
        :returns: The retrieved value.
        """
        cur_obj = obj
        for idx in range(0, len(attribute_path) - 1):
            cur_obj = getattr(cur_obj, attribute_path[idx])
        return getattr(cur_obj, f"_{attribute_path[-1]}", None)

    def modify_item(
        self,
        what: str,
        object_id: str,
        attribute: List[str],
        arg: Union[str, int, float, List[str], Dict[str, Any]],
        token: str,
    ) -> bool:
        """
        Adjusts the value of a given field, specified by ``attribute``, on the object identified by
        ``what``/``object_id``.

        :param what: The type of object to modify.
        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        :raises ValueError: If ``attribute`` targets an internal or computed field (``uid``, ``ctime``, ``depth``, or
                             any name starting with ``_``).
        """
        self._log(
            f"modify_item({what})",
            object_id=object_id,
            attribute=".".join(attribute),
            token=token,
        )
        if any(
            name in ("uid", "ctime", "depth") or name.startswith("_")
            for name in attribute
        ):
            # uid must stay trustworthy for identity checks elsewhere (e.g. NetworkInterface's
            # duplicate detection); private fields aren't public API either. ctime is only
            # overwritten at persist time if it's still 0.0 (collection.py), so a forged non-zero
            # value would stick; depth is recomputed solely from the parent chain and a bogus
            # value can break that item's load-time resolution. Don't echo the caller-supplied
            # attribute path into the message - untrusted input in log/error text.
            raise ValueError(
                "Internal or computed attributes cannot be modified directly."
            )
        obj = self.__get_object(object_id, token)
        # Authorize against the live object, never a transaction-staged clone: __get_object()
        # above prefers an already-staged clone once one exists for this (token, object_id), so a
        # second-or-later call in the same still-open transaction would otherwise authorize
        # against state captured at the first call instead of current live state (G-01b). Only
        # re-resolve the live object in that case - a first call has no clone yet, so `obj` above
        # is already live, and a second, type-agnostic lookup would be pure waste.
        live_obj = None
        if (
            token
            and token in self.transactions
            and object_id in self.transactions[token]
        ):
            live_obj = self.__get_live_object_for_auth(object_id)
        self.check_access(token, f"modify_{what}", live_obj or obj, attribute)

        if token in self.transactions and object_id not in self.transactions[token]:
            new_obj = cast(InheritableItem, obj.make_clone(keep_uid=True))
            self.transactions[token][object_id] = TransactionTuple(
                what,
                new_obj,
                False,
                obj.mtime,
                obj.uid,
                [],
                f"modify_{what}",
                None,
            )
            new_obj.in_transaction = True
            obj = new_obj
        elif token not in self.transactions and object_id not in self.unsaved_items:
            # Classic (non-transaction) edit of an already-existing item: give this edit its own
            # private clone instead of mutating the live, shared object directly, and capture the
            # live object's mtime so save_item() can detect a concurrent modification.
            with self.editing_items_lock:
                per_token = self.editing_items.setdefault(token, {})
                entry = per_token.get(object_id)
                if entry is None:
                    new_obj = obj.make_clone(keep_uid=True)
                    per_token[object_id] = EditingItemTuple(
                        what, new_obj, obj.mtime, time.time()
                    )
                    obj = new_obj
                else:
                    obj = entry.ref

        if (
            len(attribute) > 0
            and attribute[0] in ["parent", "profile", "distro"]
            and token in self.transactions
        ):
            self.transactions[token][object_id].item_modifications.append(
                TransactionItemModifications(
                    attribute,
                    self.__get_raw_value(obj, attribute),
                    arg.uid if isinstance(arg, base_item.BaseItem) else arg,
                )
            )
            for what, parent, to_delete, _, _, _, _, _ in self.transactions[
                token
            ].values():
                if what in InheritableItem.TYPE_DEPENDENCIES and parent.uid == arg:
                    for (
                        dependant_item_type,
                        dependant_type_attribute,
                    ) in InheritableItem.TYPE_DEPENDENCIES[what]:
                        if (
                            dependant_item_type == obj.COLLECTION_TYPE
                            and dependant_type_attribute == attribute[0]
                        ):
                            if to_delete:
                                raise ValueError(
                                    "Parent object has been deleted in current transaction."
                                )

                            # replace the string argument with the corresponding unsaved object from transactions
                            if hasattr(obj, attribute[0]):
                                setattr(obj, attribute[0], parent)
                                return True

        cur_obj = obj
        for idx in range(0, len(attribute) - 1):
            if not hasattr(cur_obj, attribute[idx]):
                return False
            cur_obj = getattr(cur_obj, attribute[idx])
        if token in self.transactions:
            self.transactions[token][object_id].item_modifications.append(
                TransactionItemModifications(
                    attribute,
                    getattr(cur_obj, f"_{attribute[-1]}", None),
                    arg.uid if isinstance(arg, base_item.BaseItem) else arg,
                )
            )
        setattr(cur_obj, attribute[-1], arg)
        return True

    def modify_distro(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a distribution.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("distro", object_id, attribute, arg, token)

    def modify_profile(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a profile.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("profile", object_id, attribute, arg, token)

    def modify_system(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a system.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("system", object_id, attribute, arg, token)

    def modify_image(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of an image.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("image", object_id, attribute, arg, token)

    def modify_repo(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a repository.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("repo", object_id, attribute, arg, token)

    def modify_menu(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a menu.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("menu", object_id, attribute, arg, token)

    def modify_network_interface(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a network_interface.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("network_interface", object_id, attribute, arg, token)

    def modify_template(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a template.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("template", object_id, attribute, arg, token)

    def modify_distro_group(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a distro group.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("distro_group", object_id, attribute, arg, token)

    def modify_profile_group(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a profile group.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("profile_group", object_id, attribute, arg, token)

    def modify_system_group(
        self, object_id: str, attribute: List[str], arg: Any, token: str
    ) -> bool:
        """
        Modify a single attribute of a system group.

        :param object_id: The id of the object which shall be modified.
        :param attribute: The attribute name which shall be edited.
        :param arg: The new value for the argument.
        :param token: The API-token obtained via the login() method.
        :return: True if the action was successful. Otherwise False.
        """
        return self.modify_item("system_group", object_id, attribute, arg, token)

    def modify_setting(
        self,
        setting_name: str,
        value: Union[str, bool, float, int, Dict[Any, Any], List[Any]],
        token: str,
    ) -> int:
        """
        Modify a single attribute of a setting.

        :param setting_name: The name of the setting which shall be adjusted.
        :param value: The new value for the setting.
        :param token: The API-token obtained via the login() method.
        :return: 0 on success, 1 on error.
        """
        if not self.api.settings().allow_dynamic_settings:
            self._log(
                "modify_setting - feature turned off but was tried to be accessed",
                token=token,
            )
            return 1
        self._log(f"modify_setting({setting_name})", token=token)
        if not hasattr(self.api.settings(), setting_name):
            self.logger.warning("Setting did not exist!")
            return 1
        self.check_access(token, "modify_setting")
        self._log(f"modify_setting({setting_name})", token=token)
        try:
            if isinstance(getattr(self.api.settings(), setting_name), str):
                value = str(value)
            elif isinstance(getattr(self.api.settings(), setting_name), bool):
                value = self.api.input_boolean(value)  # type: ignore
            elif isinstance(getattr(self.api.settings(), setting_name), int):
                value = int(value)  # type: ignore
            elif isinstance(getattr(self.api.settings(), setting_name), float):
                value = float(value)  # type: ignore
            elif isinstance(getattr(self.api.settings(), setting_name), list):
                value = self.api.input_string_or_list_no_inherit(value)  # type: ignore
            elif isinstance(getattr(self.api.settings(), setting_name), dict):
                value = self.api.input_string_or_dict_no_inherit(value)  # type: ignore
            else:
                self.logger.error(
                    "modify_setting(%s) - Wrong type for value", setting_name
                )
                return 1
        except TypeError:
            return 1
        except ValueError:
            return 1

        setattr(self.api.settings(), setting_name, value)
        self.api.clean_items_cache(self.api.settings())
        self.api.settings().save()
        return 0

    def auto_add_repos(self, token: str):
        """
        Import any repos this server's distros know about and mirror them. Calls
        :meth:`cobbler.api.CobblerAPI.auto_add_repos`.

        :param token: The API-token obtained via the login() method.
        """
        self.check_access(token, "new_repo")
        self.api.auto_add_repos()
        return True

    def save_item(
        self,
        what: str,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param what: The type of object which shall be saved. This corresponds to the collections.
        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        self._log(f"save_item({what})", object_id=object_id, token=token)
        live_obj = self.__get_object(object_id, token)
        obj = live_obj

        # Authorize against BOTH objects: the live object (so a since-revoked grant can't be
        # exercised via a stale clone) and the staged clone if it differs from it (so the object
        # actually being persisted is covered too, since modify_item() edits a private clone).
        expected_mtime: Optional[float] = None
        with self.editing_items_lock:
            per_token = self.editing_items.get(token)
            entry = None
            if per_token is not None and object_id in per_token:
                entry = per_token.pop(object_id)
                if not per_token:
                    del self.editing_items[token]
        if entry is not None:
            obj = entry.ref
            expected_mtime = entry.mtime

        self.check_access(token, f"save_{what}", live_obj)
        if obj is not live_obj:
            self.check_access(token, f"save_{what}", obj)
        if token in self.transactions and object_id in self.transactions[token]:
            # obj.check_if_valid()
            # the object will be saved in commit_transaction()
            return True

        if editmode == "new":
            self.api.add_item(
                what,
                obj,
                check_for_duplicate_names=True,
                with_triggers=with_triggers,
                with_sync=with_sync,
                expected_mtime=expected_mtime,
            )
        else:
            self.api.add_item(
                what,
                obj,
                with_triggers=with_triggers,
                with_sync=with_sync,
                expected_mtime=expected_mtime,
            )
        if object_id in self.unsaved_items:
            del self.unsaved_items[object_id]
        return True

    def save_distro(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "distro",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_profile(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "profile",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_system(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "system",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_image(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "image",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_repo(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "repo",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_menu(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "menu",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_network_interface(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "network_interface",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_template(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "template",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_distro_group(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "distro_group",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_profile_group(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "profile_group",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def save_system_group(
        self,
        object_id: str,
        with_triggers: bool = True,
        with_sync: bool = True,
        editmode: str = "bypass",
        token: str = "",
    ) -> bool:
        """
        Saves a newly created or modified object to disk. Calling save is required for any changes to persist.

        :param object_id: The id of the object to save.
        :param with_triggers: If triggers should be run during save. Set to False to suppress per-save triggers.
        :param with_sync: If a Cobbler sync should be executed after save. Set to False to suppress per-save syncs.
        :param editmode: The mode which shall be used to persist the changes. Currently "new" and "bypass" are
                         supported.
        :param token: The API-token obtained via the login() method.
        :return: True if the action succeeded.
        """
        return self.save_item(
            "system_group",
            object_id,
            with_triggers=with_triggers,
            with_sync=with_sync,
            editmode=editmode,
            token=token,
        )

    def is_autoinstall_in_use(
        self, autoinstall_uid: str, token: Optional[str] = None, **rest: Any
    ) -> bool:
        """
        Check if the auto-installation template is referenced by at least one Profile or System.

        :param autoinstall_uid: The id of the autoinstall template to check for references.
        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: True if this is the case, otherwise False.
        """
        self._log("is_autoinstall_in_use", token=token)
        template_obj = self.api.find_template(False, False, uid=autoinstall_uid)
        if template_obj is None or isinstance(template_obj, list):
            raise ValueError("Requested autoinstall template not found!")
        return self.api.is_autoinstall_in_use(template_obj)

    def generate_autoinstall(
        self,
        obj_identifier: str = "",
        obj_type: str = "profile",
        obj_field: str = "name",
        autoinstaller_file: str = "",
        autoinstaller_subfile: str = "",
    ) -> str:
        """
        Generate the auto-installation file and return it.

        :param obj_identifier: The identifier of the object to generate the file for.
        :param obj_type: Must be either the str "profile" or "system".
        :param obj_field: Must be either the str "name" or "uid".
        :param autoinstaller_file: The name or UID (per ``obj_field``) of the autoinstall template to render. If
            empty, the autoinstall template assigned to the resolved object is used instead.
        :param autoinstaller_subfile: For autoinstallation types that are made up of several files (currently only
            cloud-init, with "user-data", "vendor-data", "meta-data" and "network-config"), this selects which of
            those sub-files to generate. Unused for single-file autoinstallation types.
        :return: The str representation of the file.
        """
        self._log("generate_autoinstall")
        if obj_type not in ("profile", "system"):
            raise ValueError("Incorrect obj_type for generate_autoinstall!")
        if obj_field not in ("name", "uid"):
            raise ValueError("Incorrect obj_field for generate_autoinstall!")
        if not isinstance(obj_identifier, str):  # type: ignore
            raise TypeError("Incorrect type for obj_identifier. Must be of type str!")
        search_result = self.api.find_items(
            obj_type, criteria={obj_field: obj_identifier}, return_list=False
        )
        if search_result is None or isinstance(search_result, list):
            raise ValueError(f"Ambigous or no search result for {obj_type}!")
        search_result_template: Optional[Union["Template", List["Template"]]]
        if autoinstaller_file == "":
            search_result_template = search_result.autoinstall  # type: ignore
        else:
            search_result_template = self.api.find_template(
                False, False, **{obj_field: autoinstaller_file}
            )
        if search_result_template is None or isinstance(search_result_template, list):
            raise ValueError("Ambigous or no search result for template!")
        return self.api.generate_autoinstall(
            obj=search_result,
            autoinstall_template=search_result_template,  # type: ignore
            autoinstaller_subfile=autoinstaller_subfile,
        )

    def generate_ipxe(
        self,
        profile_uid: Optional[str] = None,
        image_uid: Optional[str] = None,
        system_uid: Optional[str] = None,
        **rest: Any,
    ) -> str:
        """
        Generate the ipxe configuration.

        :param profile_uid: The id of the profile to generate iPXE config for.
        :param image_uid: The id of the image to generate iPXE config for.
        :param system_uid: The id of the system to generate iPXE config for.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The configuration as a str representation.
        """
        self._log("generate_ipxe")
        profile_obj = self.__resolve_optional_uid(self.api.find_profile, profile_uid)
        image_obj = self.__resolve_optional_uid(self.api.find_image, image_uid)
        system_obj = self.__resolve_optional_uid(self.api.find_system, system_uid)
        return self.api.generate_ipxe(profile_obj, image_obj, system_obj)

    def generate_bootcfg(
        self,
        profile_uid: Optional[str] = None,
        system_uid: Optional[str] = None,
        **rest: Any,
    ) -> str:
        """
        This generates the bootcfg for a system which is related to a certain profile.

        :param profile_uid: The id of the profile which is associated to the system.
        :param system_uid: The id of the system which the bootcfg should be generated for.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The generated bootcfg.
        """
        self._log("generate_bootcfg")
        profile_obj = self.__resolve_optional_uid(self.api.find_profile, profile_uid)
        system_obj = self.__resolve_optional_uid(self.api.find_system, system_uid)
        return self.api.generate_bootcfg(profile_obj, system_obj)

    def generate_script(
        self,
        profile_uid: Optional[str] = None,
        system_uid: Optional[str] = None,
        name: str = "",
    ) -> str:
        """
        This generates the autoinstall script for a system or profile. Profile and System cannot be both given, if they
        are, Profile wins.

        :param profile_uid: The id of the profile to generate the script for.
        :param system_uid: The id of the system to generate the script for.
        :param name: Name of the generated script. Must only contain alphanumeric characters, dots and underscores.
        :return: Some generated script.
        """
        # This is duplicated from tftpgen.py to prevent log poisoning via a template engine (Cheetah, Jinja2).
        if not validate_autoinstall_script_name(name):
            raise ValueError('"name" handed to generate_script was not valid!')
        self._log(f'generate_script, name is "{name}"')
        profile_obj = self.__resolve_optional_uid(self.api.find_profile, profile_uid)
        system_obj = self.__resolve_optional_uid(self.api.find_system, system_uid)
        return self.api.generate_script(profile_obj, system_obj, name)

    def dump_vars(
        self, item_uuid: str, formatted_output: bool = False, remove_dicts: bool = True
    ):
        """
        Dumps all variables related to an object, identified by its item uid rather than a Python object reference.

        .. seealso:: Logically identical to :func:`~cobbler.api.CobblerAPI.dump_vars`, which takes the object itself
                     instead of a uid.
        """
        try:
            obj = cast(item.BootableItem, self.__get_object(item_uuid))
        except ValueError as error:
            raise ValueError(f'Item with uuid "{item_uuid}" does not exist!') from error
        result = self.api.dump_vars(obj, formatted_output, remove_dicts)
        self._log(str(result))
        return result

    def get_blended_data(
        self,
        profile_uid: Optional[str] = None,
        system_uid: Optional[str] = None,
    ):
        """
        Combine all data which is available from a profile and system together and return it.

        .. deprecated:: 4.0.0
           Please make use of the dump_vars endpoint.

        :param profile_uid: The id of the profile of the system.
        :param system_uid: The id of the system for which the data should be rendered.
        :return: All values which could be blended together through the inheritance chain.
        """
        obj: "BootableItem"
        if profile_uid is not None and profile_uid != "":
            search_result = self.api.find_profile(uid=profile_uid)
            if search_result is None or isinstance(search_result, list):
                raise CobblerItemNotFoundError(f"profile not found: {profile_uid}")
            obj = search_result
        elif system_uid is not None and system_uid != "":
            search_result = self.api.find_system(uid=system_uid)  # type: ignore
            if search_result is None or isinstance(search_result, list):
                raise CobblerItemNotFoundError(f"system not found: {system_uid}")
            obj = search_result
        else:
            raise CX("internal error, no system or profile specified")
        data = utils.blender(self.api, True, obj)
        return self.xmlrpc_hacks(data)

    def get_settings(self, token: Optional[str] = None, **rest: Any) -> Dict[str, Any]:
        """
        Return the contents of our settings file, which is a dict.

        :param token: The API-token obtained via the login() method.
        :param rest: Unused parameter.
        :return: Get the settings which are currently in Cobbler present.
        """
        # self._log("get_settings", token=token)
        results = self.api.settings().to_dict()
        # self._log("my settings are: %s" % results, debug=True)
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_signatures(
        self, token: Optional[str] = None, **rest: Any
    ) -> Dict[Any, Any]:
        """
        Return the contents of the API signatures

        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: Get the content of the currently loaded signatures file.
        """
        self._log("get_signatures", token=token)
        results = self.api.get_signatures()
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_valid_breeds(self, token: Optional[str] = None, **rest: Any) -> List[str]:
        """
        Return the list of valid breeds as read in from the distro signatures data

        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: All valid OS-Breeds which are present in Cobbler.
        """
        self._log("get_valid_breeds", token=token)
        results = self.api.get_valid_breeds()
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_valid_os_versions_for_breed(
        self, breed: str, token: Optional[str] = None, **rest: Any
    ) -> List[str]:
        """
        Return the list of valid os_versions for the given breed

        :param breed: The OS-Breed which is requested.
        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: All valid OS-versions for a certain breed.
        """
        self._log("get_valid_os_versions_for_breed", token=token)
        results = self.api.get_valid_os_versions_for_breed(breed)
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_valid_os_versions(
        self, token: Optional[str] = None, **rest: Any
    ) -> List[str]:
        """
        Return the list of valid os_versions as read in from the distro signatures data

        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: Get all valid OS-Versions
        """
        self._log("get_valid_os_versions", token=token)
        results = self.api.get_valid_os_versions()
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_valid_archs(self, token: Optional[str] = None) -> List[str]:
        """
        Return the list of valid architectures as read in from the distro signatures data

        :param token: The API-token obtained via the login() method.
        :return: Get a list of all valid architectures.
        """
        self._log("get_valid_archs", token=token)
        results = self.api.get_valid_archs()
        return self.xmlrpc_hacks(results)  # type: ignore

    def get_valid_distro_boot_loaders(
        self, distro_uid: Optional[str], token: Optional[str] = None
    ) -> List[str]:
        """
        Return the list of valid boot loaders for the distro

        :param token: The API-token obtained via the login() method.
        :param distro_uid: The id of the distro for which the boot loaders should be looked up.
        :return: Get a list of all valid boot loaders.
        """
        self._log("get_valid_distro_boot_loaders", token=token)
        if distro_uid is None:
            return [value.value for value in utils.get_supported_system_boot_loaders()]
        obj = self.api.find_distro(uid=distro_uid)
        if obj is None or isinstance(obj, list):
            return [f"# object not found: {distro_uid}"]
        return [value.value for value in self.api.get_valid_obj_boot_loaders(obj)]  # type: ignore[arg-type]

    def get_valid_image_boot_loaders(
        self, image_uid: Optional[str], token: Optional[str] = None
    ) -> List[str]:
        """
        Return the list of valid boot loaders for the image

        :param token: The API-token obtained via the login() method.
        :param image_uid: The id of the image for which the boot loaders should be looked up.
        :return: Get a list of all valid boot loaders.
        """
        self._log("get_valid_image_boot_loaders", token=token)
        if image_uid is None:
            return [value.value for value in utils.get_supported_system_boot_loaders()]
        obj = self.api.find_image(uid=image_uid)
        if obj is None:
            return [f"# object not found: {image_uid}"]
        return [value.value for value in self.api.get_valid_obj_boot_loaders(obj)]  # type: ignore[arg-type]

    def get_valid_profile_boot_loaders(
        self, profile_uid: Optional[str], token: Optional[str] = None
    ) -> List[str]:
        """
        Return the list of valid boot loaders for the profile

        :param token: The API-token obtained via the login() method.
        :param profile_uid: The id of the profile for which the boot loaders should be looked up.
        :return: Get a list of all valid boot loaders.
        """
        self._log("get_valid_profile_boot_loaders", token=token)
        if profile_uid is None:
            return [value.value for value in utils.get_supported_system_boot_loaders()]
        obj = self.api.find_profile(uid=profile_uid)
        if obj is None or isinstance(obj, list):
            return [f"# object not found: {profile_uid}"]
        distro = obj.get_conceptual_parent()
        return [value.value for value in self.api.get_valid_obj_boot_loaders(distro)]  # type: ignore[arg-type]

    def get_valid_system_boot_loaders(
        self, system_uid: Optional[str], token: Optional[str] = None
    ) -> List[str]:
        """
        Return the list of valid boot loaders for the system

        :param token: The API-token obtained via the login() method.
        :param system_uid: The id of the system for which the boot loaders should be looked up.
        :return: Get a list of all valid boot loaders.
        """
        self._log("get_valid_system_boot_loaders", token=token)
        if system_uid is None:
            return [value.value for value in utils.get_supported_system_boot_loaders()]
        obj = self.api.find_system(uid=system_uid)
        if obj is None or isinstance(obj, list):
            return [f"# object not found: {system_uid}"]
        parent = obj.get_conceptual_parent()

        if parent and parent.COLLECTION_TYPE == "profile":  # type: ignore[reportUnnecessaryComparison]
            return [value.value for value in parent.boot_loaders]  # type: ignore
        return [value.value for value in self.api.get_valid_obj_boot_loaders(parent)]  # type: ignore[arg-type]

    def get_repo_config_for_profile(self, profile_uid: str, **rest: Any):
        """
        Return the yum configuration a given profile should use to obtain all of it's Cobbler associated repos.

        :param profile_uid: The id of the profile for which the repository config should be looked up.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The repository configuration for the profile.
        """
        obj = self.api.find_profile(uid=profile_uid)
        if obj is None or isinstance(obj, list):
            return f"# object not found: {profile_uid}"
        return self.api.get_repo_config_for_profile(obj)

    def get_repo_config_for_system(self, system_uid: str, **rest: Any):
        """
        Return the yum configuration a given profile should use to obtain all of it's Cobbler associated repos.

        :param system_uid: The id of the system for which the repository config should be looked up.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The repository configuration for the system.
        """
        obj = self.api.find_system(uid=system_uid)
        if obj is None or isinstance(obj, list):
            return f"# object not found: {system_uid}"
        return self.api.get_repo_config_for_system(obj)

    def get_template_file_for_profile(self, profile_uid: str, path: str, **rest: Any):
        """
        Return the templated file requested for this profile

        :param profile_uid: The id of the profile to get the template file for.
        :param path: The path to the template which is requested.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The template file as a str representation.
        """
        obj = self.api.find_profile(uid=profile_uid)
        if obj is None or isinstance(obj, list):
            return f"# object not found: {profile_uid}"
        return self.api.get_template_file_for_profile(obj, path)

    def get_template_file_for_system(self, system_uid: str, path: str, **rest: Any):
        """
        Return the templated file requested for this system

        :param system_uid: The id of the system to get the template file for.
        :param path: The path to the template which is requested.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The template file as a str representation.
        """
        obj = self.api.find_system(uid=system_uid)
        if obj is None or isinstance(obj, list):
            return f"# object not found: {system_uid}"
        return self.api.get_template_file_for_system(obj, path)

    def register_new_system(
        self, info: Dict[str, Any], token: Optional[str] = None, **rest: Any
    ) -> int:
        """
        If register_new_installs is enabled in settings, this allows /usr/bin/cobbler-register (part of the koan
        package) to add new system records remotely if they don't already exist.
        There is a cobbler_register snippet that helps with doing this automatically for new installs but it can also be
        used for existing installs.

        See "AutoRegistration" on the Wiki.

        :param info: The system information which is provided by the system.
        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: Return 0 if everything succeeded.
        """

        if not self.api.settings().register_new_installs:
            raise CX("registration is disabled in cobbler settings")

        # validate input
        name = info.get("name", "")
        profile = info.get("profile", "")
        hostname = info.get("hostname", "")
        interfaces = info.get("interfaces", {})
        ilen = len(list(interfaces.keys()))

        if name == "":
            raise CX("no system name submitted")
        if profile == "":
            raise CX("profile not submitted")
        if ilen == 0:
            raise CX("no interfaces submitted")
        if ilen >= 64:
            raise CX("too many interfaces submitted")

        # validate things first
        name = info.get("name", "")
        inames = list(interfaces.keys())
        if self.api.find_system(name=name):
            raise CX("system name conflicts")
        if hostname != "" and self.api.find_system(hostname=hostname):
            raise CX("hostname conflicts")

        for iname in inames:
            mac = info["interfaces"][iname].get("mac_address", "")
            ip_address = info["interfaces"][iname].get("ip_address", "")
            if ip_address.find("/") != -1:
                raise CX("no CIDR ips are allowed")
            if mac == "":
                raise CX(f"missing MAC address for interface {iname}")
            if mac != "":
                system = self.api.find_system(mac_address=mac)
                if system is not None:
                    raise CX(f"mac conflict: {mac}")
            if ip_address != "":
                system = self.api.find_system(ip_address=ip_address)
                if system is not None:
                    raise CX(f"ip conflict: {ip_address}")

        # looks like we can go ahead and create a system now
        obj = self.api.new_system()
        obj.profile = profile
        obj.name = name
        if hostname != "":
            obj.hostname = hostname
        obj.netboot_enabled = False
        self.api.add_system(obj)
        for iname in inames:
            if info["interfaces"][iname].get("bridge", "") == 1:
                # don't add bridges
                continue
            mac = info["interfaces"][iname].get("mac_address", "")
            ip_address = info["interfaces"][iname].get("ip_address", "")
            netmask = info["interfaces"][iname].get("netmask", "")
            if mac == "?":
                # see koan/utils.py for explanation of network info discovery
                continue
            new_network_interface = self.api.new_network_interface(system_uid=obj.uid)
            new_network_interface.name = iname
            new_network_interface.mac_address = mac
            new_network_interface.ipv4.address = ip_address
            new_network_interface.ipv4.netmask = netmask
            if ip_address not in ("", "?"):
                new_network_interface.ipv4.address = ip_address
            if netmask not in ("", "?"):
                new_network_interface.ipv4.netmask = netmask
            self.api.add_network_interface(new_network_interface)
        return 0

    def disable_netboot(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> bool:
        """
        This is a feature used by the ``pxe_just_once`` support, see manpage. Sets the given system to no-longer PXE.
        Disabled by default as this requires public API access and is technically a read-write operation.

        :param object_id: The id of the system to disable netboot for.
        :param token: The API-token obtained via the login() method.
        :param rest: This parameter is unused.
        :return: A boolean indicated the success of the action.
        """
        self._log("disable_netboot", token=token, object_id=object_id)
        obj = self.api.find_system(uid=object_id)
        if obj is None or isinstance(obj, list):
            # system not found!
            return False
        return self.api.disable_netboot(obj)

    def upload_log_data(
        self,
        sys_name: str,
        file: str,
        size: int,
        offset: int,
        data: "xmlrpc.client.Binary",
        token: Optional[str] = None,
    ) -> bool:
        """
        This is a logger function used by the "anamon" logging system to upload all sorts of misc data from Anaconda.
        As it's a bit of a potential log-flooder, it's off by default and needs to be enabled in our settings.

        :param sys_name: The name of the system for which to upload log data.
        :param file: The file where the log data should be put.
        :param size: The size of the data which will be received.
        :param offset: The offset in the file where the data will be written to.
        :param data: The data that should be logged.
        :param token: The API-token obtained via the login() method.
        :return: True if everything succeeded.
        """
        if not self.api.settings().anamon_enabled:
            # Feature disabled!
            return False

        if not self.__validate_log_data_params(
            sys_name, file, size, offset, data.data, token
        ):
            return False

        self._log(
            f"upload_log_data (file: '{file}', size: {size}, offset: {offset})",
            token=token,
            name=sys_name,
        )

        # Find matching system or profile record
        obj = self.api.find_system(name=sys_name)
        if obj is None or isinstance(obj, list):
            obj = self.api.find_profile(name=sys_name)  # type: ignore
            if obj is None or isinstance(obj, list):
                # system or profile not found!
                self._log(
                    "upload_log_data - WARNING - system or profile not found in Cobbler",
                    token=token,
                    name=sys_name,
                )
                return False

        return self.__upload_file(obj.name, file, size, offset, data.data)

    def __validate_log_data_params(
        self,
        sys_name: str,
        logfile_name: str,
        size: int,
        offset: int,
        data: bytes,
        token: Optional[str] = None,
    ) -> bool:
        # Validate all types
        if not (
            isinstance(sys_name, str)  # type: ignore
            and isinstance(logfile_name, str)  # type: ignore
            and isinstance(size, int)  # type: ignore
            and isinstance(offset, int)  # type: ignore
            and isinstance(data, bytes)  # type: ignore
        ):
            self.logger.warning(
                "upload_log_data - One of the parameters handed over had an invalid type!"
            )
            return False
        if token is not None and not isinstance(token, str):  # type: ignore
            self.logger.warning(
                "upload_log_data - token was given but had an invalid type."
            )
            return False
        # Validate sys_name with item regex
        if not re.fullmatch(base_item.RE_OBJECT_NAME, sys_name):
            self.logger.warning(
                "upload_log_data - The provided sys_name contained invalid characters!"
            )
            return False
        # Validate logfile_name - this uses the script name validation, possibly we need our own for this one later
        if not validate_autoinstall_script_name(logfile_name):
            self.logger.warning(
                "upload_log_data - The provided file contained invalid characters!"
            )
            return False
        return True

    def __upload_file(
        self, sys_name: str, logfile_name: str, size: int, offset: int, data: bytes
    ) -> bool:
        """
        Files can be uploaded in chunks, if so the size describes the chunk rather than the whole file. The offset
        indicates where the chunk belongs the special offset -1 is used to indicate the final chunk.

        :param sys_name: the name of the system
        :param logfile_name: the name of the file
        :param size: size of contents (bytes)
        :param offset: the offset of the chunk
        :param data: base64 encoded file contents
        :return: True if the action succeeded.
        """
        if offset != -1:
            if size != len(data):
                return False

        # FIXME: Get the base directory from Cobbler app-settings
        anamon_base_directory = "/var/log/cobbler/anamon"
        anamon_sys_directory = os.path.join(anamon_base_directory, sys_name)

        file_name = os.path.join(anamon_sys_directory, logfile_name)
        normalized_path = os.path.normpath(file_name)
        if not normalized_path.startswith(anamon_sys_directory):
            self.logger.warning(
                "upload_log_data: built path for the logfile was outside of the Cobbler-Anamon log "
                "directory!"
            )
            return False

        if not os.path.isdir(anamon_sys_directory):
            os.mkdir(anamon_sys_directory, 0o755)

        try:
            file_stats = os.lstat(file_name)
        except OSError as error:
            if error.errno == errno.ENOENT:
                pass
            else:
                raise
        else:
            if not stat.S_ISREG(file_stats.st_mode):
                raise CX(f"destination not a file: {file_name}")

        # TODO: See if we can simplify this at a later point
        uploaded_file_fd = os.open(
            file_name, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644
        )
        # log_error("fd=%r" %fd)
        try:
            if offset == 0 or (offset == -1 and size == len(data)):
                # truncate file
                fcntl.lockf(uploaded_file_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    os.ftruncate(uploaded_file_fd, 0)
                    # log_error("truncating fd %r to 0" %fd)
                finally:
                    fcntl.lockf(uploaded_file_fd, fcntl.LOCK_UN)
            if offset == -1:
                os.lseek(uploaded_file_fd, 0, 2)
            else:
                os.lseek(uploaded_file_fd, offset, 0)
            # write contents
            fcntl.lockf(
                uploaded_file_fd, fcntl.LOCK_EX | fcntl.LOCK_NB, len(data), 0, 2
            )
            try:
                os.write(uploaded_file_fd, data)
                # log_error("wrote contents")
            finally:
                fcntl.lockf(uploaded_file_fd, fcntl.LOCK_UN, len(data), 0, 2)
            if offset == -1:
                # truncate file
                fcntl.lockf(uploaded_file_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    os.ftruncate(uploaded_file_fd, size)
                    # log_error("truncating fd %r to size %r" % (fd,size))
                finally:
                    fcntl.lockf(uploaded_file_fd, fcntl.LOCK_UN)
        finally:
            os.close(uploaded_file_fd)
        return True

    def run_install_triggers(
        self,
        mode: str,
        objtype: str,
        name: str,
        ip: str,
        token: Optional[str] = None,
        **rest: Any,
    ):
        """
        This is a feature used to run the pre/post install triggers.
        See CobblerTriggers on Wiki for details

        :param mode: The mode of the triggers. May be "pre", "post" or "firstboot".
        :param objtype: The type of object. This should correspond to the collection type.
        :param name: The name of the object. Intentionally a name rather than a uid, unlike most of the rest of this
                     class: the value is forwarded verbatim to the trigger script and never looked up, so a uid would
                     only add a resolution cost (see the comment below) without any correctness benefit.
        :param ip: The ip of the objet.
        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: True if everything worked correctly.
        """
        self._log("run_install_triggers", token=token)

        if mode not in ("pre", "post", "firstboot"):
            return False
        if objtype not in ("system", "profile"):
            return False

        # The trigger script is called with name,mac, and ip as arguments 1,2, and 3 we do not do API lookups here
        # because they are rather expensive at install time if reinstalling all of a cluster all at once.
        # We can do that at "cobbler check" time.
        utils.run_triggers(
            self.api,
            None,
            f"/var/lib/cobbler/triggers/install/{mode}/*",
            additional=[objtype, name, ip],
        )
        return True

    def version(self, token: Optional[str] = None, **rest: Any):
        """
        Return the Cobbler version for compatibility testing with remote applications.
        See api.py for documentation.

        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The short version of Cobbler.
        """
        self._log("version", token=token)
        return self.api.version()

    def extended_version(
        self, token: Optional[str] = None, **rest: Any
    ) -> Dict[str, Union[str, List[str]]]:
        """
        Returns the full dictionary of version information.  See api.py for documentation.

        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The extended version of Cobbler
        """
        self._log("version", token=token)
        return self.api.version(extended=True)  # type: ignore

    def get_distros_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Return all of the distro objects that have been modified after mtime.

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_distros_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_profiles_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_profiles_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_systems_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_systems_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_repos_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_repos_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_images_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_images_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_menus_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_menus_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_network_interfaces_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_network_interfaces_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_templates_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_templates_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_distro_groups_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_distro_groups_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_profile_groups_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_profile_groups_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_system_groups_since(
        self, mtime: float
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        See documentation for get_distros_since

        :param mtime: The time after which all items should be included. Everything before this will be excluded.
        :return: The list of items which were modified after ``mtime``.
        """
        data = self.api.get_system_groups_since(mtime, collapse=True)
        return self.xmlrpc_hacks(data)

    def get_repos_compatible_with_profile(
        self, profile_uid: str, token: Optional[str] = None, **rest: Any
    ) -> List[Dict[Any, Any]]:
        """
        Get repos that can be used with a given profile.

        :param profile_uid: The id of the profile to check for compatibility.
        :param token: The API-token obtained via the login() method.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The list of compatible repositories.
        """
        self._log("get_repos_compatible_with_profile", token=token)
        profile_obj = self.api.find_profile(uid=profile_uid)
        if profile_obj is None or isinstance(profile_obj, list):
            self.logger.info(
                'The profile id supplied ("%s") for get_repos_compatible_with_profile was not'
                "existing",
                profile_uid,
            )
            return []
        return self.api.get_repos_compatible_with_profile(profile_obj)  # type: ignore[arg-type]

    def find_system_by_dns_name(self, dns_name: str) -> Dict[str, Any]:
        """
        This is used by the puppet external nodes feature.

        :param dns_name: The dns name of the system. This should be the fqdn and not only the hostname.
        :return: All system information or an empty dict.
        """
        # FIXME: expose generic finds for other methods
        # WARNING: this function is /not/ expected to stay in Cobbler long term
        system = self.api.find_system(dns_name=dns_name)
        if system is None or isinstance(system, list):
            return {}
        return self.get_system_as_rendered(system.uid)  # type: ignore

    def get_distro_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get distribution after passing through Cobbler's inheritance engine.

        :param object_id: The id of the distro to get.
        :param token: authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the distro.
        """

        self._log("get_distro_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_distro(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))
        return self.xmlrpc_hacks({})

    def get_profile_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get profile after passing through Cobbler's inheritance engine.

        :param object_id: The id of the profile to get.
        :param token: authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the profile.
        """

        self._log("get_profile_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_profile(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))
        return self.xmlrpc_hacks({})

    def get_system_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get system after passing through Cobbler's inheritance engine.

        :param object_id: The id of the system to get.
        :param token: authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the system, including a rendered ``pxelinux.cfg`` entry if
            the system is management-supported.
        """

        self._log("get_system_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_system(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            _dict = utils.blender(self.api, True, obj)
            # Generate a pxelinux.cfg?
            image_based = False
            profile: Optional[Union["Profile", "Image"]] = obj.get_conceptual_parent()  # type: ignore
            if profile is None:
                raise ValueError("Profile not found!")
            distro: Optional["Distro"] = profile.get_conceptual_parent()  # type: ignore

            arch = None
            if distro is None and profile.COLLECTION_TYPE == "image":
                image_based = True
                arch = profile.arch
            else:
                arch = distro.arch  # type: ignore

            if obj.is_management_supported():
                if not image_based:
                    _dict["pxelinux.cfg"] = self.api.generate_pxe_file(
                        None, obj, profile, distro, arch  # type: ignore
                    )
                else:
                    _dict["pxelinux.cfg"] = self.api.generate_pxe_file(
                        None, obj, None, None, arch, image=profile  # type: ignore
                    )

            return self.xmlrpc_hacks(_dict)
        return self.xmlrpc_hacks({})

    def get_repo_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get repository after passing through Cobbler's inheritance engine.

        :param object_id: The id of the repository to get.
        :param token: authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the repository.
        """

        self._log("get_repo_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_repo(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))
        return self.xmlrpc_hacks({})

    def get_image_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get image after passing through Cobbler's inheritance engine.

        :param object_id: The id of the image to get.
        :param token: authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the image.
        """

        self._log("get_image_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_image(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))
        return self.xmlrpc_hacks({})

    def get_menu_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get menu after passing through Cobbler's inheritance engine

        :param object_id: The id of the menu to get.
        :param token: Authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the menu.
        """

        self._log("get_menu_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_menu(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))
        return self.xmlrpc_hacks({})

    def get_distro_group_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get distro group after passing through Cobbler's inheritance engine

        :param object_id: The id of the DistroGroup to get.
        :param token: Authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the distro group.
        """

        self._log("get_distro_group_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_distro_group(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))  # type: ignore
        return self.xmlrpc_hacks({})

    def get_profile_group_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get profile group after passing through Cobbler's inheritance engine

        :param object_id: The id of the ProfileGroup to get.
        :param token: Authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the profile group.
        """

        self._log("get_profile_group_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_profile_group(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))  # type: ignore
        return self.xmlrpc_hacks({})

    def get_system_group_as_rendered(
        self, object_id: str, token: Optional[str] = None, **rest: Any
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Get system group after passing through Cobbler's inheritance engine

        :param object_id: The id of the SystemGroup to get.
        :param token: Authentication token
        :param rest: This is dropped in this method since it is not needed here.
        :return: The resolved (blended) representation of the system group.
        """

        self._log("get_system_group_as_rendered", object_id=object_id, token=token)
        obj = self.api.find_system_group(uid=object_id)
        if obj is not None and not isinstance(obj, list):
            return self.xmlrpc_hacks(utils.blender(self.api, True, obj))  # type: ignore
        return self.xmlrpc_hacks({})

    def get_random_mac(
        self, virt_type: str = "kvm", token: Optional[str] = None, **rest: Any
    ) -> str:
        """
        Wrapper for ``utils.get_random_mac()``. Used in the webui.

        :param virt_type: The type of the virtual machine.
        :param token: The API-token obtained via the login() method. Auth token to authenticate against the api.
        :param rest: This is dropped in this method since it is not needed here.
        :return: The random mac address which shall be used somewhere else.
        """
        # TODO: Remove rest param
        self._log("get_random_mac", token=None)
        return utils.get_random_mac(self.api, virt_type)

    def xmlrpc_hacks(
        self, data: Optional[Union[List[Any], Dict[Any, Any], int, str, float]]
    ) -> Union[List[Any], Dict[Any, Any], int, str, float]:
        """
        Convert None in XMLRPC to just '~' to make extra sure a client that can't allow_none can deal with this.

        ALSO: a weird hack ensuring that when dicts with integer keys (or other types) are transmitted with string keys.

        :param data: The data to prepare for the XMLRPC response.
        :return: The converted data.
        """
        return utils.strip_none(data)

    def get_status(
        self, mode: str = "normal", token: Optional[str] = None, **rest: Any
    ) -> Union[Dict[Any, Any], str]:
        """
        Returns the same information as `cobbler status`
        While a read-only operation, this requires a token because it's potentially a fair amount of I/O

        :param mode: How the status should be presented.
        :param token: The API-token obtained via the login() method. Auth token to authenticate against the api.
        :param rest: This parameter is currently unused for this method.
        :return: The human or machine readable status of the status of Cobbler.
        """
        self.check_access(token, "sync")
        return self.api.status(mode=mode)

    def __get_random(self, length: int) -> str:
        """
        Get a random string of a desired length.

        :param length: The length (in bytes read from ``/dev/urandom`` before base64-encoding) of the random string.
        :return: A random string of the desired length from ``/dev/urandom``.
        """
        b64 = base64.b64encode(os.urandom(length))
        return b64.decode()

    def __make_token(self, user: str) -> str:
        """
        Returns a new random token.

        :param user: The user for which the token should be generated.
        :return: The token which was generated.
        """
        b64 = self.__get_random(25)
        self.token_cache[b64] = (time.time(), user)
        return b64

    @staticmethod
    def __is_token(token: Optional[str]) -> bool:
        """
        Simple check to validate if it is a token.

        __make_token() uses 25 as the length of bytes that means we need to padding bytes to have a 34 character str.
        Because base64 specifies that the number of padding bytes are shown via equal characters, we have a 36 character
        long str in the end in every case.

        :param token: The str which should be checked.
        :return: True in case the validation succeeds, otherwise False.
        """
        return isinstance(token, str) and len(token) == 36

    def __invalidate_expired_tokens(self) -> None:
        """
        Deletes any login tokens that might have expired. Also removes expired events.
        """
        timenow = time.time()
        for token in list(self.token_cache.keys()):
            tokentime, _ = self.token_cache[token]
            if timenow > tokentime + self.api.settings().auth_token_expiration:
                self._log("expiring token", token=token, debug=True)
                del self.token_cache[token]
                # An open transaction has no timeout of its own and never re-authorizes once a
                # clone is staged (see __get_object()/transaction_commit()) - once its token is
                # gone, the transaction must go with it rather than linger indefinitely.
                self.transactions.pop(token, None)
        # and also expired objects
        for oid in list(self.unsaved_items.keys()):
            tokentime, _ = self.unsaved_items[oid]
            if timenow > tokentime + CACHE_TIMEOUT:
                del self.unsaved_items[oid]
        with self.editing_items_lock:
            for tok in list(self.editing_items.keys()):
                per_token = self.editing_items[tok]
                for oid in list(per_token.keys()):
                    if timenow > per_token[oid].time + CACHE_TIMEOUT:
                        del per_token[oid]
                if not per_token:
                    del self.editing_items[tok]
        for tid in list(self.events.keys()):
            event = self.events[tid]
            if timenow > event.statetime + float(EVENT_TIMEOUT):
                del self.events[tid]
            # logfile cleanup should be dealt w/ by logrotate

    def __validate_user(self, input_user: str, input_password: str) -> bool:
        """
        Returns whether this user/pass combo should be given access to the Cobbler read-write API.

        For the system user, this answer is always "yes", but it is only valid for the socket interface.

        :param input_user: The user to validate.
        :param input_password: The password to validate.
        :return: If the authentication was successful ``True`` is returned. ``False`` in all other cases.
        """
        return self.api.authenticate(input_user, input_password)

    def __validate_token(self, token: Optional[str]) -> bool:
        """
        Checks to see if an API method can be called when the given token is passed in. Updates the timestamp of the
        token automatically to prevent the need to repeatedly call login(). Any method that needs access control should
        call this before doing anything else.

        :param token: The token to validate.
        :return: True if access is allowed, otherwise False.
        """
        self.__invalidate_expired_tokens()

        if token in self.token_cache:
            user = self.get_user_from_token(token)
            if user == "<system>":
                # system token is only valid over Unix socket
                return False
            self.token_cache[token] = (time.time(), user)  # update to prevent timeout
            return True
        self._log("invalid token", token=token)
        return False

    def __name_to_object(self, resource: str, name: str) -> Optional["ITEM"]:  # type: ignore
        result: Optional["ITEM"] = None
        if resource.find("distro") != -1:
            result = self.api.find_distro(return_list=False, name=name)  # type: ignore
        if resource.find("profile") != -1:
            result = self.api.find_profile(return_list=False, name=name)  # type: ignore
        if resource.find("system") != -1:
            result = self.api.find_system(return_list=False, name=name)  # type: ignore
        if resource.find("repo") != -1:
            result = self.api.find_repo(return_list=False, name=name)  # type: ignore
        if resource.find("menu") != -1:
            result = self.api.find_menu(return_list=False, name=name)  # type: ignore
        if resource.find("network_interface") != -1:
            result = self.api.find_network_interface(return_list=False, name=name)  # type: ignore
        if isinstance(result, list):
            raise ValueError("Search is not allowed to return list!")
        return result

    def check_access_no_fail(
        self, token: str, resource: str, arg1: Optional[str] = None, arg2: Any = None
    ) -> int:
        """
        This is called by the WUI to decide whether an element is editable or not. It differs form check_access in that
        it is supposed to /not/ log the access checks (TBA) and does not raise exceptions.

        :param token: The token to check access for.
        :param resource: The resource for which access shall be checked.
        :param arg1: Arguments to hand to the authorization provider.
        :param arg2: Arguments to hand to the authorization provider.
        :return: 1 if the object is editable or 0 otherwise.
        """
        need_remap = False
        for item_type in [
            "distro",
            "profile",
            "system",
            "repo",
            "image",
            "menu",
            "network_interface",
        ]:
            if arg1 is not None and resource.find(item_type) != -1:
                need_remap = True
                break

        if need_remap:
            # we're called with an object name, but need an object
            arg1 = self.__name_to_object(resource, arg1)  # type: ignore

        try:
            self.check_access(token, resource, arg1, arg2)
            return 1
        except Exception:
            utils.log_exc()
            return 0

    def check_access(
        self,
        token: Optional[str],
        resource: str,
        arg1: Any = None,
        arg2: Any = None,
    ) -> int:
        """
        Check if the token which was provided has access.

        :param token: The token to check access for.
        :param resource: The resource for which access shall be checked.
        :param arg1: Arguments to hand to the authorization provider.
        :param arg2: Arguments to hand to the authorization provider.
        :return: If the operation was successful, returns ``1`` (or another truthy code from the configured
                 authorization module).
        :raises CobblerAuthorizationError: If the authorization check fails (falsy return from the
                                           authorization module).
        """
        user = self.get_user_from_token(token)
        if user == "<DIRECT>":
            self._log("CLI Authorized", debug=True)
            return 1
        return_code = self.api.authorize(user, resource, arg1, arg2)
        self._log(f"{user} authorization result: {return_code}", debug=True)
        if not return_code:
            raise CobblerAuthorizationError(f"authorization failure for user {user}")
        return return_code

    def get_authn_module_name(self, token: str) -> str:
        """
        Get the name of the currently used authentication module.

        :param token: The API-token obtained via the login() method. Cobbler token, obtained form login()
        :return: The name of the module.
        """
        user = self.get_user_from_token(token)
        if user != "<DIRECT>":
            raise CobblerAuthorizationError(
                f"authorization failure for user {user} attempting to access authn module name"
            )
        return self.api.get_module_name_from_file("authentication", "module")

    def login(self, login_user: str, login_password: str) -> str:
        """
        Takes a username and password, validates it, and if successful returns a random login token which must be used
        on subsequent method calls. The token will time out after a set interval if not used. Re-logging in permitted.

        :param login_user: The username which is used to authenticate at Cobbler.
        :param login_password:  The password which is used to authenticate at Cobbler.
        :return: The token which can be used further on.
        """
        # if shared secret access is requested, don't bother hitting the auth plugin
        if login_user == "":
            if self.shared_secret == -1:
                raise ValueError("login failed(<DIRECT>)")
            if login_password == self.shared_secret:
                return self.__make_token("<DIRECT>")
            raise ValueError("login failed due to missing username!")

        # This should not log to disk OR make events as we're going to call it like crazy in CobblerWeb. Just failed
        # attempts.
        if self.__validate_user(login_user, login_password):
            token = self.__make_token(login_user)
            return token
        raise ValueError(f"login failed ({login_user})")

    def logout(self, token: str) -> bool:
        """
        Retires a token ahead of the timeout.

        :param token: The API-token obtained via the login() method. Cobbler token, obtained form login()
        :return: if operation was successful or not
        """
        self._log("logout", token=token)
        if token in self.token_cache:
            del self.token_cache[token]
            self.transactions.pop(token, None)
            return True
        return False

    def token_check(self, token: str) -> bool:
        """
        Checks to make sure a token is valid or not.

        :param token: The API-token obtained via the login() method. Cobbler token, obtained form login()
        :return: if operation was successful or not
        """
        return self.__validate_token(token)

    def sync_dhcp(self, token: str) -> bool:
        """
        Run sync code, which should complete before XMLRPC timeout. We can't do reposync this way. Would be nice to
        send output over AJAX/other later.

        :param token: The API-token obtained via the login() method. Cobbler token, obtained form login()
        :return: bool if operation was successful
        """
        self._log("sync_dhcp", token=token)
        self.check_access(token, "sync")
        self.api.sync_dhcp()
        return True

    def sync(self, token: str) -> bool:
        """
        Run sync code, which should complete before XMLRPC timeout. We can't do reposync this way. Would be nice to
        send output over AJAX/other later.

        :param token: The API-token obtained via the login() method. Cobbler token, obtained form login()
        :return: bool if operation was successful
        """
        # FIXME: performance
        self._log("sync", token=token)
        self.check_access(token, "sync")
        self.api.sync()
        return True

    def get_config_data(self, hostname: str) -> str:
        """
        Generate configuration data for the system specified by hostname.

        :param hostname: The hostname for what to get the config data of.
        :return: The config data as a json for Koan.
        """
        self._log(f"get_config_data for {hostname}")
        return self.api.get_config_data(hostname)

    def clear_system_logs(self, object_id: str, token: str) -> bool:
        """
        clears console logs of a system

        :param object_id: The object id of the system to clear the logs of.
        :param token: The API-token obtained via the login() method.
        :return: True if the operation succeeds.
        """
        try:
            obj: Optional["system.System"] = self.__get_object(object_id, token)  # type: ignore
        except ValueError:
            obj = None
        self.check_access(token, "clear_system_logs", obj)
        if obj is None:
            return False
        self.api.clear_logs(obj)
        return True

    def input_string_or_list_no_inherit(
        self, options: Optional[Union[str, List[Any]]]
    ) -> List[Any]:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_string_or_list_no_inherit`
        """
        return self.api.input_string_or_list_no_inherit(options)

    def input_string_or_list(
        self, options: Optional[Union[str, List[Any]]]
    ) -> Union[List[Any], str]:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_string_or_list`
        """
        return self.api.input_string_or_list(options)

    def input_string_or_dict(
        self,
        options: Union[str, List[Any], Dict[Any, Any]],
        allow_multiples: bool = True,
    ) -> Union[str, Dict[Any, Any]]:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_string_or_dict`
        """
        return self.api.input_string_or_dict(options, allow_multiples=allow_multiples)

    def input_string_or_dict_no_inherit(
        self,
        options: Union[str, List[Any], Dict[Any, Any]],
        allow_multiples: bool = True,
    ) -> Dict[Any, Any]:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_string_or_dict_no_inherit`
        """
        return self.api.input_string_or_dict_no_inherit(
            options, allow_multiples=allow_multiples
        )

    def input_boolean(self, value: Union[str, bool, int]) -> bool:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_boolean`
        """
        return self.api.input_boolean(value)

    def input_int(self, value: Union[str, int, float]) -> int:
        """
        .. seealso:: :func:`~cobbler.api.CobblerAPI.input_int`
        """
        return self.api.input_int(value)

    def get_tftp_file(
        self, path: str, offset: int, size: int, token: str
    ) -> Tuple[bytes, int]:
        """
        Generate and return a file for a TFTP client.

        :param path: Path to file
        :param token: The API-token obtained via the login() method
        :param offset: Offset of the requested chunk in the file
        :param size: Size of the requested chunk in the file
        :return: The requested chunk and the length of the whole file
        """
        self._log("get_tftp_file", token=token)
        self.check_access(token, "get_tftp_file")
        return self.api.get_tftp_file(path, offset, size)

    def transaction_begin(self, token: str) -> bool:
        """
        Begins a new transaction for the logged-in client.
        Transactions allow multiple API operations (``new_*``, ``get_*``,
        ``modify_*``, ``copy_*``, ``remove_*``) to be grouped atomically. All modifications
        made within a transaction are isolated until committed.
        Other clients won't see changes until the transaction is committed.

        :param token: The API-token obtained via the login() method.
        :return: bool if operation was successful
        """
        self.transactions[token] = {}
        return True

    def transaction_commit(self, token: str) -> bool:
        """
        Commits a transaction.

        This performs validation and applies all accumulated transaction operations:

        1. Checks for conflicting external modifications. If any object was modified
           outside the transaction (mtime mismatch), the commit fails and all changes
           are discarded.
        2. Objects are added/modified in dependency order (e.g. Distro - Profile)
        3. Objects are removed in reverse dependency order (e.g. Profile - Distro)
        4. Rebuilds the PXE configuration once at the end

        :param token: The API-token obtained via the login() method.
        :return: bool if operation was successful
        """
        if token not in self.transactions:
            raise ValueError(
                "No open transaction for this token (it may have expired or the token was "
                "invalidated)."
            )
        try:
            # Each staged operation was only authorized once, at stage time, against whatever was
            # live then. Re-check against current live state immediately before persisting, so an
            # access change that happened after staging (but before commit) is still honored -
            # add_remove_items() itself only re-validates mtime, never authorization.
            for object_id, txn in self.transactions[token].items():
                live_obj = self.api.find_items(
                    txn.what, criteria={"uid": object_id}, return_list=False
                )
                auth_obj = (
                    txn.ref
                    if live_obj is None or isinstance(live_obj, list)
                    else live_obj
                )
                self.check_access(token, txn.resource, auth_obj)
                if txn.source_uid is not None:
                    # A copy_item()/rename_item() entry's own uid is brand new and never
                    # persisted, so the live-object lookup above always misses it and auth_obj
                    # falls back to the frozen clone made at staging time. Re-check against the
                    # actual live source object too, so an access change made to it between
                    # staging and commit isn't masked by that fallback. The source may itself be
                    # only transaction-local (e.g. copying/renaming a copy staged earlier in the
                    # same transaction, never persisted) - prefer that staged entry's current ref
                    # over a real collection lookup, same preference order __get_object() uses.
                    source_txn = self.transactions[token].get(txn.source_uid)
                    if source_txn is not None and not source_txn.to_delete:
                        live_source: Optional["BaseItem"] = source_txn.ref
                    else:
                        found_source = self.api.find_items(
                            txn.what,
                            criteria={"uid": txn.source_uid},
                            return_list=False,
                        )
                        live_source = (
                            None if isinstance(found_source, list) else found_source
                        )
                    if live_source is None:
                        raise ValueError(
                            f"Source object for {txn.resource} no longer exists."
                        )
                    self.check_access(token, txn.resource, live_source)
            self.api.add_remove_items(list(self.transactions[token].values()))
        finally:
            del self.transactions[token]
        return True

    def transaction_abort(self, token: str) -> bool:
        """
        Aborts current transaction, all changes are discarded.

        :param token: The API-token obtained via the login() method.
        :return: bool if operation was successful
        """
        if token not in self.transactions:
            raise ValueError(
                "No open transaction for this token (it may have expired or the token was "
                "invalidated)."
            )
        del self.transactions[token]
        return True


# *********************************************************************************


class RequestHandler(SimpleXMLRPCRequestHandler):
    """
    Custom request handler class for our XML-RPC server. This provides custom headers to allow usage behind proxies.
    """

    def do_OPTIONS(self) -> None:
        """
        Set the HTTP status code for all of our reponses that we send and set the custom headers.
        """
        # pylint: disable=invalid-name
        self.send_response(200)
        self.end_headers()

    def end_headers(self) -> None:
        """
        Add custom headers to all of our responses.
        """
        self.send_header(
            "Access-Control-Allow-Headers",
            "Origin, X-Requested-With, Content-Type, Accept",
        )
        self.send_header("Access-Control-Allow-Origin", "*")
        SimpleXMLRPCRequestHandler.end_headers(self)


class CobblerXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    """
    This is the class for the main Cobbler XMLRPC Server. This class does not directly contain all XMLRPC methods. It
    just starts the server.
    """

    def __init__(self, args: Any, use_ipv6: bool = False) -> None:
        """
        The constructor for the main Cobbler XMLRPC server.

        :param args: Arguments which are handed to the Python XMLRPC server.
        :param use_ipv6: If True, bind an IPv6 (``AF_INET6``) socket instead of the default IPv4 one.
        """
        self.allow_reuse_address = True
        if use_ipv6:
            self.address_family = socket.AF_INET6
        xmlrpc.server.SimpleXMLRPCServer.__init__(
            self, args, requestHandler=RequestHandler
        )


# *********************************************************************************


class ProxiedXMLRPCInterface:
    """
    This interface allows proxying request through another class.
    """

    def __init__(self, api: "CobblerAPI", proxy_class: Type[Any]) -> None:
        """
        Constructor to initialize the interface for proxing requests.

        :param api: The api object to resolve information with
        :param proxy_class: The class which proxies the requests.
        """
        self.proxied = proxy_class(api)
        self.logger = self.proxied.api.logger

    def _dispatch(self, method: str, params: Any, **rest: Any) -> Any:
        """
        This method magically registers the methods at the XMLRPC interface.

        :param method: The method to register.
        :param params: The params for the method.
        :param rest: This gets dropped curently.
        :return: The result of the method.
        """
        # TODO: Drop rest param
        if method.startswith("_") or method == "background_load_items":
            raise CobblerAuthorizationError("forbidden method")

        if not hasattr(self.proxied, method):
            raise CX(f"unknown remote method '{method}'")

        method_handle = getattr(self.proxied, method)

        # FIXME: see if this works without extra boilerplate
        try:
            # Shared lock to suspend execution of background_load_items
            self.proxied.load_items_lock.acquire(blocking=False)
            return method_handle(*params)
        except Exception as exception:
            utils.log_exc()
            raise exception
        finally:
            self.proxied.load_items_lock.release()
