*********************************
Updates to the yaml-settings-file
*********************************

Starting with 4.0.0
###################

- The deprecated ``settings.d`` directory and its ``include`` key (deprecated since 3.3.0) have been removed.
- ``mgmt_classes``/``mgmt_parameters`` were removed, both as global settings and as per-item fields. The Management
  Classes feature no longer exists.
- ``manage_dhcp`` is no longer a ``settings.yaml`` key. It still exists as a read-only, computed property
  (``manage_dhcp_v4 or manage_dhcp_v6``) for API consumers, but you can no longer set it directly; use
  ``manage_dhcp_v4``/``manage_dhcp_v6`` instead.
- ``jinja2_includedir``, ``iso_template_dir``, ``boot_loader_conf_template_dir``, ``autoinstall_snippets_dir`` and
  ``windows_template_dir`` were removed. Their on-disk contents are migrated into the new ``Template`` item collection
  (see :ref:`templating`).
- The standalone ``/etc/cobbler/mongodb.conf`` and ``/etc/cobbler/modules.conf`` files are gone. Their settings now live
  directly in ``settings.yaml`` under the new ``mongodb`` and ``modules`` keys; existing values are carried over
  automatically and the old files are deleted during migration.
- ``convert_server_to_ip`` changed from a plain boolean to an object: ``{enabled: bool, protocol: "ipv4"|"ipv6"}``. Old
  boolean values migrate to ``{enabled: <old value>, protocol: "ipv4"}``.
- ``nsupdate_tsig_algorithm``/``nsupdate_tsig_key`` were replaced by ``nsupdate_tsig``, a per-nameserver mapping of TSIG
  keys. A new ``nsupdate_mgm_txt`` toggle was also added.
- New optional settings were added: ``redhat_management_user``/``redhat_management_password`` (an alternate
  Satellite/Spacewalk registration method), ``xmlrpc_bind_address_v4``/``xmlrpc_bind_address_v6``/``xmlrpc_host`` (for
  split-container deployments, see :ref:`docker-deployment`), ``uyuni_authentication_endpoint``, ``autoinstall_scheme``,
  ``autoinstall_templates_allow_new_files`` and ``memory_indexes``. None of these require changes to an existing
  settings file, as they all have defaults.

.. _migration-autoinstall-tags:

Manual step after the migration: tag the autoinstall templates
===============================================================

.. warning::

   The automatic migration to 4.0.0 does **not** tag the autoinstall templates it creates. Until an administrator
   tags them, no profile, system or image that uses one of them can be installed automatically. Check this after every
   migration from 3.3.x.

What the migration does
-----------------------

Every autoinstall file that a profile, system or image references, as well as the global ``autoinstall`` default, is
turned into a :class:`~cobbler.items.template.Template` item. The item is named after the old path with every ``/``
replaced by ``:``, e.g. ``orthos_autoinstall/SLE-15-SP4-Full-LATEST.xml`` becomes
``orthos_autoinstall:SLE-15-SP4-Full-LATEST.xml``. The template engine is taken from ``default_template_type``. The
migrated item has **no tags**.

Why this breaks installations
-----------------------------

Since 4.0.0 the tags of a template tell Cobbler which kind of autoinstallation file it is (see :ref:`templating`). An
autoinstall template without such a tag causes two problems:

#. Cobbler cannot choose an installer parameter for the kernel command line. It logs
   ``Unsupported autoinstaller type for SUSE!`` (or ``... for Debian/Ubuntu!``) once per rendered boot entry and leaves
   the parameter out. The machine then boots the installer without the URL of the autoinstallation file. For SUSE the
   parameters are ``autoyast=`` and ``inst.auto=``, for Debian and Ubuntu they are the cloud-init and preseed ones.
#. Cobbler cannot choose the generator that renders the autoinstallation file. A request for the file does not return
   the rendered file, it returns only the comment ``# This automatic OS installation file had errors that prevented it
   from being rendered correctly.``, with the details in ``cobbler.log``.

Because ``cobbler sync`` writes the kernel command lines, the first symptom is usually the warning above in the log
during the first sync after the migration, and installers that start interactively.

Why this is not done automatically
----------------------------------

The type of an autoinstallation file cannot be derived reliably by the migration. A file extension is ambiguous (``.xml``
may be an AutoYaST profile, a Windows answer file or a Xen answer file; ``.json`` may be an Agama profile or something
else), one template can be referenced by distributions of different breeds, and custom naming or content decides what a
file really is. A wrong guess would silently pick a wrong generator, which is harder to find than an explicit warning.
The migration therefore leaves the decision to the administrator.

How to fix it
-------------

Set the matching tag on each migrated autoinstall template. The tag values are the members of
:class:`cobbler.enums.AutoinstallerType`. The most common ones are:

.. list-table::
   :header-rows: 1

   * - Tag
     - Type of the autoinstallation file
   * - ``autoyast``
     - SUSE AutoYaST profile
   * - ``agama``
     - SUSE Agama profile
   * - ``kickstart``
     - Red Hat family Kickstart file
   * - ``preseed``
     - Debian/Ubuntu preseed file
   * - ``cloud-init``
     - cloud-init based autoinstallation (Ubuntu live-server)

#. Find the affected templates. The warnings in ``cobbler.log`` name the breed, and ``cobbler template list`` shows the
   migrated templates. ``cobbler template report --name=<name>`` shows the tags of one template.
#. Set the tag. ``--tags`` replaces the complete tag list, so include any tag that is already set::

      cobbler template edit --name=orthos_autoinstall:SLE-15-SP4-Full-LATEST.xml --tags=autoyast

#. Run ``cobbler sync``. The kernel command lines are regenerated during the sync, so the tags only show up in the boot
   configuration afterwards.
#. Verify the result: the warning is gone from the log, the boot configuration below ``tftpboot_location`` contains
   the installer parameter (for example ``autoyast=http://<server>/cblr/svc/op/autoinstall/...``) and the autoinstall
   URL returns the rendered file and not the comment about the rendering errors.

.. _migration-snippet-references:

Manual step after the migration: update the references to snippets and includes
================================================================================

.. warning::

   The automatic migration renames every snippet and every Jinja2 include file, but it does **not** update the
   references to them inside your other templates. Until an administrator updates them, the rendered autoinstallation
   files miss the content of every snippet and include.

What the migration does
-----------------------

Every file below the removed ``autoinstall_snippets_dir`` and ``jinja2_includedir`` directories is copied below
``autoinstall_templates_dir`` (into ``snippets/`` and ``jinja2/``) and registered as a
:class:`~cobbler.items.template.Template` item. The name of the item is the old path, prefixed with ``snippets`` or
``jinja2``, with every ``/`` replaced by ``:``:

.. list-table::
   :header-rows: 1

   * - Old file
     - Name of the Template item
   * - ``<autoinstall_snippets_dir>/orthos_autoinstall/boot_loader.xml``
     - ``snippets:orthos_autoinstall:boot_loader.xml``
   * - ``<jinja2_includedir>/common/network.j2``
     - ``jinja2:common:network.j2``

The migration writes one warning to ``cobbler.log`` that lists every renamed file as ``old path -> new name`` (the
message starts with ``<number> snippet/jinja2-include file(s) were migrated to named Template records``). Keep this
list, it is the complete mapping you need for the steps below. The old directories are not read by Cobbler anymore.

Why this breaks installations
-----------------------------

Cobbler 4.0.0 looks up snippets and includes by the name of the Template item, not by a path in the file system. A
reference that still uses the old path does not match any Template item anymore:

* In a Cheetah template ``SNIPPET::orthos_autoinstall/boot_loader.xml`` is replaced by the line
  ``# Error: no snippet data for orthos_autoinstall/boot_loader.xml``. Cobbler still renders the rest of the file, so
  the result looks complete, but the content of the snippet is missing. For an AutoYaST file this means that every
  section which is built from a snippet, for example the bootloader section, is empty.
* In a Jinja2 template ``{% include "common/network.j2" %}`` fails and Cobbler returns the comment
  ``# EXCEPTION OCCURRED DURING JINJA2 TEMPLATE PROCESSING`` instead of the file.

Why this is not done automatically
----------------------------------

Updating the references means parsing and rewriting arbitrary Cheetah and Jinja2 syntax in all templates, including
references that are built dynamically from variables. The risk of silently damaging a working template is higher than
the benefit, so the migration only reports the mapping and leaves the change to the administrator.

How to fix it
-------------

#. Take the list of renamed files from the migration warning in ``cobbler.log``.
#. Search the template files below ``autoinstall_templates_dir`` for the old paths, for example with
   ``grep -rn "SNIPPET::\|include" /var/lib/cobbler/templates``. Do not forget references inside the migrated snippets
   and includes themselves, as they can include each other.
#. Replace every reference with the new name:

   * **Cheetah:** write ``$SNIPPET('<new name>')``. Do **not** use the ``SNIPPET::<new name>`` shorthand. It only
     accepts the characters ``A-Z a-z 0-9 _ - / .`` and therefore ends at the first ``:`` of the new name. It would
     look for a snippet called ``snippets``::

        SNIPPET::orthos_autoinstall/boot_loader.xml
        # becomes
        $SNIPPET('snippets:orthos_autoinstall:boot_loader.xml')

   * **Jinja2:** keep the ``include`` (or ``extends``) statement and only replace the name. The name is matched
     exactly::

        {% include "common/network.j2" %}
        {# becomes #}
        {% include "jinja2:common:network.j2" %}

#. Refresh Cobbler's template cache, as templates are cached in memory after they were edited on disk::

      cobbler template refresh

#. Verify the result: fetch the autoinstallation file of a profile or system and check that it contains the content of
   the snippets and no line starting with ``# Error: no snippet data``. The log should not contain
   ``Requested Cheetah Snippet not found!`` anymore.

.. _migration-distro-signatures:

Manual step after the package upgrade: replace the distro signatures file
=========================================================================

.. warning::

   Cobbler 4.0.0 and newer refuses to start with the ``distro_signatures.json`` of a 3.x installation. Replace the file
   **before** the first start of the new ``cobblerd``.

Symptoms
--------

``cobblerd`` exits during startup. ``cobbler.log`` (or the journal) shows::

   ERROR | Failed to load signatures from "/var/lib/cobbler/distro_signatures.json"
   libcobblersignatures.exceptions.SignaturesValidationError: Invalid data for OS breed 'redhat': The boot_loaders should be a dict.

If the file is missing completely, the error is ``SignaturesImportError: Could not read signatures file``.

Cause
-----

The format of the file changed between 3.3 and 4.0. Both package formats treat ``/var/lib/cobbler/distro_signatures.json``
as a configuration file, so a copy that was modified locally, for example by ``cobbler signature update``, is **kept**
during the package upgrade and the new file is stored next to it:

* RPM (``%config(noreplace)``): the new file is saved as ``distro_signatures.json.rpmnew``.
* DEB (conffile): ``dpkg`` asks whether to keep your version. If you keep it, the maintainer's version is saved as
  ``distro_signatures.json.dpkg-dist``. With ``--force-confold`` or in non-interactive upgrades the old file is kept
  without asking.

If the file was never modified, the package replaces it and nothing has to be done.

How to fix it
-------------

#. Stop ``cobblerd``, if it is running or restarting in a loop.
#. Keep a copy of the old file, for example as ``distro_signatures.json.3x``.
#. Install the new file. Use one of these sources:

   * the ``.rpmnew`` or ``.dpkg-dist`` file from the upgrade, moved over ``distro_signatures.json``, or
   * a download of the current file from the default of ``signature_url``
     (``https://cobbler.github.io/libcobblersignatures/data/v3/distro_signatures.json``), stored at the path of
     ``signature_path``.

#. Check ``signature_url`` in ``settings.yaml``. If it is set to an old value such as
   ``https://cobbler.github.io/signatures/3.0.x/latest.json``, remove the key so the default applies. Otherwise the next
   ``cobbler signature update`` downloads a 3.x file again and ``cobblerd`` fails at the next start. See
   :ref:`settings-ref` for both settings.
#. Start ``cobblerd`` and make sure the error above is gone from the log.

Starting with 3.3.5
###################

- Two new settings were added: ``cache_enabled`` and ``lazy_start``. Both are optional booleans, so existing settings
  files migrate without needing any changes.

Starting with 3.3.3
###################

- ``default_virt_file_size`` is now a float as intended.
- We added the ``proxies`` key for first-level Uyuni & SUSE Manager support. It is optional, so you can ignore it if you
  don't run one of the two solutions or a derivative of it.

Starting with 3.3.2
###################

- After community feedback we changed the default of the auto-migration to be disabled. It can be re-enabled via the
  already known methods ``cobbler-settings``-Tool, the settings file key ``auto_migrate_settings`` and the Daemon flag.
  We have decided to not change the flag for existing installations.

Starting with 3.3.1
###################

- There is a new setting ``bootloaders_shim_location``. For details please refer to the appropriate section below.

Starting with 3.3.0
###################

- The setting ``enable_gpxe`` was replaced with ``enable_ipxe``.

- The ``settings.d`` directory (``/etc/cobbler/settings.d/``) was deprecated and will be removed in the future.

- There is a new CLI tool called ``cobbler-settings`` which can be used to validate and migrate settings files from
  differente versions and to modify keys in the current settings file. Have a look at the migration matrix in the next
  paragraph to see the supported migration paths. Furthermore the auto migration feature can be enabled or disabled.

- A new settings auto migration feature was implemented which automatically updates the settings when installing a new
  version. A backup of the old settings file will be created in the same folder beforehand.

Starting with 3.2.1
###################

- We require the extension ``.yaml`` on our settings file to indicate the format of the file to editors and comply to
  standards of the YAML specification.
- We require the usage of booleans in the format of ``True`` and ``False``. If you have old integer style booleans with
  ``1`` and ``0`` this is fine but you may should convert them as soon as possible. We may decide in a future version to
  enforce our new way in a stricter manner. Automatic conversion is only done on a best-effort/available-resources
  basis.
- We enforce the types of values to the keys. Additional unexpected keys will throw errors. If you have those used in
  Cobbler please report this in our issue tracker. We have decided to go this way to be able to rely on the existence of
  the values. This gives us the freedom to write fewer access checks to the settings without losing stability.
