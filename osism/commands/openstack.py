# SPDX-License-Identifier: Apache-2.0

import argparse
import os
import subprocess

from cliff.command import Command
from loguru import logger

DEFAULT_CLOUD = "admin"


class _PassthroughParser(argparse.ArgumentParser):
    """Argument parser for a transparent OpenStack CLI passthrough.

    ``argparse.REMAINDER`` only starts capturing at the first *positional*
    token, so any OpenStack global option placed before the subcommand
    (``--os-interface``, ``--os-region-name``, ...) would be matched against
    this wrapper's own options and rejected. cliff calls ``parse_args()`` in
    ``App.run_subcommand``; delegating that to ``parse_known_args()`` lets the
    wrapper consume only its own options (``--cloud``) and forward everything
    else verbatim, preserving order.

    cliff's *app-level* parser consumes its own global options (``--debug``,
    ``-h``/``--help``, ``-v``/``-q``, ``--version``, ``--log-file``) wherever
    they appear, but not after a ``--``. A leading ``--`` is removed, so
    ``osism openstack -- --debug server list`` runs ``openstack --debug
    server list``. The OpenStack CLI rejects a leading ``--``, so this is
    unambiguous; a ``--`` anywhere else is forwarded unchanged.
    """

    def parse_args(self, args=None, namespace=None):
        namespace, arguments = self.parse_known_args(args, namespace)
        if arguments[:1] == ["--"]:
            arguments = arguments[1:]
        # Cloud setup runs for namespace.cloud; a --cloud after the leading
        # "--" would reach the OpenStack CLI instead. A forwarded "--" ends
        # the check: after it, --cloud is a literal argument.
        options = arguments[: arguments.index("--")] if "--" in arguments else arguments
        if any(a == "--cloud" or a.startswith("--cloud=") for a in options):
            self.error("--cloud must come before '--'")
        namespace.arguments = arguments
        return namespace


class Run(Command):
    """Run the OpenStack CLI against a configured cloud.

    Everything other than ``--cloud`` and ``--no-cloud`` is forwarded
    verbatim to the ``openstack`` CLI, including global options that precede
    the subcommand, e.g. ``osism openstack --os-region-name RegionOne server
    list``. Select the cloud profile with ``--cloud`` rather than
    ``--os-cloud``; the latter is injected automatically and rejected when
    passed through. ``--no-cloud`` selects no profile and injects no
    credentials; authentication and cloud selection are left to the
    OpenStack CLI, e.g. for calls that bring their own authentication as
    options (``--os-auth-type v3oidcpassword ...``). Options the osism CLI
    itself uses (--debug, -h/--help, -v, -q, --version, --log-file) need a
    leading "--": e.g. "osism openstack -- --debug server list" or "osism
    openstack -- server list --help".
    """

    def get_parser(self, prog_name):
        # Build our own parser instead of super().get_parser(): we need the
        # _PassthroughParser class, allow_abbrev=False so a forwarded token
        # like "--clou" is not silently expanded to this wrapper's --cloud,
        # and add_help=False so -h/--help is forwarded to the OpenStack CLI.
        parser = _PassthroughParser(
            prog=prog_name,
            description=self.get_description(),
            add_help=False,
            allow_abbrev=False,
        )
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument(
            "--cloud",
            type=str,
            default=None,
            help=f"Cloud name in clouds.yaml (default: {DEFAULT_CLOUD})",
        )
        selection.add_argument(
            "--no-cloud",
            action="store_true",
            help="Do not select a cloud profile or inject credentials. Leave "
            "authentication and cloud selection to the OpenStack CLI.",
        )
        return parser

    def take_action(self, parsed_args):
        from osism.tasks.openstack import (
            CloudSetup,
            prepare_cloud_environment,
            prepare_no_cloud_environment,
            release_cloud_environment,
        )

        # The cloud profile is selected with --cloud; injecting it as
        # --os-cloud as well would be ambiguous and order-dependent. This is a
        # best-effort guard: it matches "--os-cloud"/"--os-cloud=" exactly and
        # does not catch an argparse-style abbreviation (e.g. "--os-clou") that
        # openstackclient might still expand downstream.
        if any(
            arg == "--os-cloud" or arg.startswith("--os-cloud=")
            for arg in parsed_args.arguments
        ):
            logger.error(
                "Do not pass '--os-cloud' through to the OpenStack CLI; "
                "use the '--cloud' option to select the cloud profile."
            )
            return 1

        if parsed_args.no_cloud:
            cloud = None
            cloud_env = prepare_no_cloud_environment()
        else:
            # An explicit empty --cloud is rejected by the setup, not
            # replaced by the default
            cloud = DEFAULT_CLOUD if parsed_args.cloud is None else parsed_args.cloud
            cloud_env = prepare_cloud_environment(cloud)
        try:
            if cloud_env.status is CloudSetup.ERROR:
                where = f" for '{cloud}'" if cloud else ""
                logger.error(f"Failed to set up cloud environment{where}")
                return 1
            if cloud is not None and cloud_env.status is CloudSetup.NOT_CONFIGURED:
                # Commands such as '--version', '--help' or a profile with
                # application credentials need no password from osism
                logger.warning(
                    f"No credentials configured for cloud '{cloud}'; "
                    "running the OpenStack CLI with the unmodified clouds.yml"
                )

            command = ["openstack"]
            if cloud is not None:
                command += ["--os-cloud", cloud]
            command += list(parsed_args.arguments)
            # Log only the leading subcommand tokens and an argument count: the
            # forwarded vector routinely carries secrets (e.g. 'user create
            # --password ...', '--secret ...') that must not end up in durable
            # debug logs.
            subcommand = []
            for arg in parsed_args.arguments:
                if arg.startswith("-"):
                    break
                subcommand.append(arg)
            logger.debug(
                "Running 'openstack {}' {} ({} argument(s))".format(
                    " ".join(subcommand) or "<no subcommand>",
                    f"against cloud '{cloud}'" if cloud else "without a cloud",
                    len(parsed_args.arguments),
                )
            )

            try:
                # No shell=True and command is a list, so the passed-through
                # arguments are exec'd directly without shell interpretation;
                # this is an intentional, transparent CLI passthrough.
                # The generated client config reaches the CLI through
                # OS_CLIENT_CONFIG_FILE/OS_CLIENT_SECURE_FILE; the working
                # directory stays the caller's, so relative paths (e.g.
                # 'image save --file x.raw') resolve where the user expects.
                # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                result = subprocess.run(
                    command, env={**os.environ, **cloud_env.env}, check=False
                )
                return result.returncode
            except FileNotFoundError:
                logger.error(
                    "OpenStack CLI ('openstack') not found. "
                    "Is python-openstackclient installed in the image?"
                )
                return 1
        finally:
            release_cloud_environment(cloud_env)
