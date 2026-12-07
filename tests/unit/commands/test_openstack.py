# SPDX-License-Identifier: Apache-2.0

"""Tests for the ``osism openstack`` passthrough command.

These cover the wrapper contract:

- subcommands and parameters are passed straight through to the
  ``openstack`` CLI, defaulting to the ``admin`` cloud;
- OpenStack global options that precede the subcommand (e.g.
  ``--os-interface``, ``--os-region-name``) are forwarded verbatim
  rather than rejected;
- ``--cloud`` selects a different cloud profile;
- passing ``--os-cloud`` through is rejected in favour of ``--cloud``;
- a leading ``--`` is removed, so options the osism CLI itself consumes
  (``--debug``, ``--help``, ...) reach the ``openstack`` CLI after it, and
  ``--cloud`` after it is rejected; any other ``--`` is forwarded;
- the generated client config reaches the CLI through
  ``OS_CLIENT_CONFIG_FILE``/``OS_CLIENT_SECURE_FILE`` on top of the caller's
  environment, and the cloud environment is released on every path;
- a failed cloud setup short-circuits before the CLI is invoked;
- the CLI's exit code is propagated as the command's return code;
- registering ``openstack`` alongside ``openstack stress`` does not
  shadow the existing stress subcommand (cliff longest-prefix routing).
"""

from unittest.mock import MagicMock, patch

import pytest

from osism.commands import openstack
from osism.tasks.openstack import CloudEnvironment, CloudSetup

CLIENT_ENV = {
    "OS_CLIENT_CONFIG_FILE": "/dev/shm/x/clouds.yaml",
    "OS_CLIENT_SECURE_FILE": "/dev/shm/x/secure.yaml",
}


def _cloud_env(ok=True):
    if ok:
        return CloudEnvironment(CloudSetup.READY, "pw", dict(CLIENT_ENV), "/dev/shm/x")
    return CloudEnvironment(CloudSetup.ERROR)


def _run(args, *, ok=True, run_returncode=0):
    """Drive ``Run.take_action`` with the cloud environment and subprocess
    mocked; return ``(result, prepare, release, run)``."""
    cmd = openstack.Run(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(args)

    prepare = MagicMock(return_value=_cloud_env(ok))
    release = MagicMock()
    run = MagicMock()
    run.return_value.returncode = run_returncode

    with patch("osism.tasks.openstack.prepare_cloud_environment", prepare), patch(
        "osism.tasks.openstack.release_cloud_environment", release
    ), patch("osism.commands.openstack.subprocess.run", run):
        result = cmd.take_action(parsed_args)

    return result, prepare, release, run


def test_passes_arguments_through_with_default_cloud():
    result, prepare, release, run = _run(
        ["server", "list", "-f", "json"],
    )

    assert result == 0
    prepare.assert_called_once_with("admin")
    run.assert_called_once()
    assert run.call_args.args[0] == [
        "openstack",
        "--os-cloud",
        "admin",
        "server",
        "list",
        "-f",
        "json",
    ]
    release.assert_called_once_with(prepare.return_value)


def test_passes_generated_config_in_environment(monkeypatch):
    """The generated client config is handed to the CLI through the
    environment, on top of the caller's own environment; the working
    directory is left alone."""
    monkeypatch.setenv("OSISM_TEST_MARKER", "kept")

    result, prepare, release, run = _run(["server", "list"])

    env = run.call_args.kwargs["env"]
    assert env["OS_CLIENT_CONFIG_FILE"] == "/dev/shm/x/clouds.yaml"
    assert env["OS_CLIENT_SECURE_FILE"] == "/dev/shm/x/secure.yaml"
    assert env["OSISM_TEST_MARKER"] == "kept"
    assert "cwd" not in run.call_args.kwargs


def test_releases_after_unexpected_exception():
    cmd = openstack.Run(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["server", "list"])
    cloud_env = _cloud_env()
    release = MagicMock()

    with patch(
        "osism.tasks.openstack.prepare_cloud_environment",
        return_value=cloud_env,
    ), patch("osism.tasks.openstack.release_cloud_environment", release), patch(
        "osism.commands.openstack.subprocess.run",
        side_effect=RuntimeError("boom"),
    ):
        with pytest.raises(RuntimeError):
            cmd.take_action(parsed_args)

    release.assert_called_once_with(cloud_env)


def test_forwards_leading_global_options():
    # Regression test for the passthrough contract: OpenStack global options
    # placed *before* the subcommand must be forwarded verbatim, not rejected.
    # argparse.REMAINDER captures only from the first positional token, so the
    # parser delegates to parse_known_args to keep these intact.
    #
    # cliff's *app-level* parser consumes its own globals (--debug, -v/-q,
    # --log-file) unless they follow a "--" (see the separator tests below);
    # --os-interface / --os-region-name are forwarded because the app parser
    # does not know them.
    result, prepare, release, run = _run(
        ["--os-interface", "public", "--os-region-name", "RegionOne", "server", "list"],
    )

    assert result == 0
    prepare.assert_called_once_with("admin")
    assert run.call_args.args[0] == [
        "openstack",
        "--os-cloud",
        "admin",
        "--os-interface",
        "public",
        "--os-region-name",
        "RegionOne",
        "server",
        "list",
    ]


def test_cloud_option_selects_cloud():
    result, prepare, release, run = _run(
        ["--cloud", "octavia", "image", "list"],
    )

    assert result == 0
    prepare.assert_called_once_with("octavia")
    assert run.call_args.args[0][:5] == [
        "openstack",
        "--os-cloud",
        "octavia",
        "image",
        "list",
    ]


def test_returns_one_when_cloud_setup_fails():
    result, prepare, release, run = _run(
        ["server", "list"],
        ok=False,
    )

    assert result == 1
    run.assert_not_called()
    release.assert_called_once_with(prepare.return_value)


def test_rejects_passed_through_os_cloud():
    for args in (
        ["server", "list", "--os-cloud", "other"],
        ["server", "list", "--os-cloud=other"],
    ):
        result, prepare, release, run = _run(
            args,
        )

        assert result == 1
        prepare.assert_not_called()
        run.assert_not_called()
        release.assert_not_called()


def test_separator_is_removed():
    result, prepare, release, run = _run(
        ["--", "--debug", "server", "list", "--help"],
    )

    assert result == 0
    assert run.call_args.args[0][3:] == ["--debug", "server", "list", "--help"]


def test_only_leading_separator_is_removed():
    result, prepare, release, run = _run(
        ["--", "server", "show", "--", "-weird-name"],
    )

    assert run.call_args.args[0][3:] == ["server", "show", "--", "-weird-name"]


def test_separator_after_subcommand_is_forwarded():
    # Regression: an OpenStack end-of-options marker keeps working.
    result, prepare, release, run = _run(
        ["server", "show", "--", "-weird-name"],
    )

    assert run.call_args.args[0][3:] == ["server", "show", "--", "-weird-name"]


def test_cloud_after_forwarded_separator_is_literal():
    result, prepare, release, run = _run(
        ["--", "server", "show", "--", "--cloud"],
    )

    assert result == 0
    prepare.assert_called_once_with("admin")
    assert run.call_args.args[0][3:] == ["server", "show", "--", "--cloud"]


@pytest.mark.parametrize(
    "args",
    [["--", "--cloud", "other", "server", "list"], ["--", "--cloud=other"]],
    ids=["separate", "equals"],
)
def test_cloud_after_separator_is_rejected(args):
    cmd = openstack.Run(MagicMock(), MagicMock())

    with pytest.raises(SystemExit) as excinfo:
        cmd.get_parser("test").parse_args(args)

    assert excinfo.value.code == 2


def test_os_cloud_after_separator_is_rejected():
    result, prepare, release, run = _run(
        ["--", "--os-cloud", "other", "server", "list"],
    )

    assert result == 1
    run.assert_not_called()


def _main(argv):
    """Run the real ``osism`` entry point, so cliff's app-level parser sees
    the arguments first; return what reaches the ``openstack`` CLI."""
    from osism.main import main

    run = MagicMock()
    run.return_value.returncode = 0
    with patch(
        "osism.tasks.openstack.prepare_cloud_environment",
        return_value=_cloud_env(),
    ), patch("osism.tasks.openstack.release_cloud_environment"), patch(
        "osism.commands.openstack.subprocess.run", run
    ):
        result = main(argv)

    assert result == 0
    return run.call_args.args[0][3:]


@pytest.mark.parametrize(
    "argv, forwarded",
    [
        (
            ["openstack", "--", "--debug", "server", "list"],
            ["--debug", "server", "list"],
        ),
        (["openstack", "--", "server", "list", "--help"], ["server", "list", "--help"]),
        (
            ["openstack", "server", "show", "--", "-weird-name"],
            ["server", "show", "--", "-weird-name"],
        ),
        (["openstack", "--", "--version"], ["--version"]),
        (
            ["openstack", "--", "--log-file", "/tmp/osc.log", "server", "list"],
            ["--log-file", "/tmp/osc.log", "server", "list"],
        ),
    ],
    ids=["debug", "help", "openstack-separator", "version", "log-file"],
)
def test_app_level_forwarding(argv, forwarded):
    assert _main(argv) == forwarded


def test_app_global_option_without_separator_is_consumed():
    # Documents the cliff behaviour the separator works around.
    assert _main(["openstack", "--debug", "server", "list"]) == ["server", "list"]


def test_propagates_openstack_exit_code():
    result, prepare, release, run = _run(
        ["server", "show", "missing"],
        run_returncode=2,
    )

    assert result == 2
    release.assert_called_once_with(prepare.return_value)


def test_returns_one_when_openstack_binary_missing():
    cmd = openstack.Run(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["server", "list"])

    cloud_env = _cloud_env()
    release = MagicMock()

    with patch(
        "osism.tasks.openstack.prepare_cloud_environment",
        return_value=cloud_env,
    ), patch("osism.tasks.openstack.release_cloud_environment", release), patch(
        "osism.commands.openstack.subprocess.run",
        side_effect=FileNotFoundError,
    ):
        result = cmd.take_action(parsed_args)

    assert result == 1
    release.assert_called_once_with(cloud_env)


def test_openstack_subcommands_route_correctly():
    from cliff.commandmanager import CommandManager

    # CommandManager reads *installed* entry-point metadata, not the source
    # tree, so this assertion depends on a current editable install. After
    # editing setup.cfg without reinstalling, stale egg-info makes this fail
    # with a misleading "Unknown command ..."; it is green in CI (fresh
    # install) and after `pip install -e .` locally.
    manager = CommandManager("osism.commands")

    _, stress_name, _ = manager.find_command(["openstack", "stress"])
    assert stress_name == "openstack stress"

    _, name, remainder = manager.find_command(["openstack", "server", "list"])
    assert name == "openstack"
    assert remainder == ["server", "list"]
