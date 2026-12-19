# SPDX-License-Identifier: Apache-2.0

"""Tests for the ``osism openstack`` passthrough command.

These cover the wrapper contract:

- subcommands and parameters are passed straight through to the
  ``openstack`` CLI, defaulting to the ``admin`` cloud;
- OpenStack global options that precede the subcommand (e.g.
  ``--os-interface``, ``--os-region-name``) are forwarded verbatim
  rather than rejected;
- ``--cloud`` selects a different cloud profile;
- ``--no-cloud`` selects none: no ``--os-cloud``, no password, and only the
  no-cloud environment (an encrypted secure.yml hidden) is prepared; it
  cannot be combined with ``--cloud``;
- passing ``--os-cloud`` through is rejected in favour of ``--cloud``;
- a leading ``--`` is removed, so options the osism CLI itself consumes
  (``--debug``, ``--help``, ...) reach the ``openstack`` CLI after it, and
  ``--cloud`` after it is rejected; any other ``--`` is forwarded;
- the generated client config reaches the CLI through
  ``OS_CLIENT_CONFIG_FILE``/``OS_CLIENT_SECURE_FILE`` on top of the caller's
  environment, and the cloud environment is released on every path;
- without configured credentials the CLI runs on the unmodified config with
  one warning; a failed cloud setup short-circuits before it is invoked;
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


def _run(args, *, ok=True, run_returncode=0, cloud_env=None):
    """Drive ``Run.take_action`` with the cloud environment and subprocess
    mocked; return ``(result, prepare, release, run)``."""
    cmd = openstack.Run(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(args)

    if cloud_env is None:
        cloud_env = _cloud_env(ok)
    prepare = MagicMock(return_value=cloud_env)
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


def test_aborts_on_setup_error():
    result, prepare, release, run = _run(
        ["server", "list"],
        ok=False,
    )

    assert result == 1
    run.assert_not_called()
    release.assert_called_once_with(prepare.return_value)


def test_runs_client_when_not_configured(monkeypatch, loguru_logs):
    """Without credentials the CLI still runs, on the unmodified config:
    '--version', '--help' and application-credential profiles need none."""
    monkeypatch.setenv("OSISM_TEST_MARKER", "kept")
    unconfigured_env = {
        "OS_CLIENT_CONFIG_FILE": "/etc/openstack/clouds.yml",
        "OS_CLIENT_SECURE_FILE": "/dev/shm/y/secure.yaml",
    }
    cloud_env = CloudEnvironment(
        CloudSetup.NOT_CONFIGURED, env=dict(unconfigured_env), tmpdir="/dev/shm/y"
    )

    result, prepare, release, run = _run(
        ["--cloud", "ac", "configuration", "show"], cloud_env=cloud_env
    )

    assert result == 0
    command = run.call_args[0][0]
    assert command == ["openstack", "--os-cloud", "ac", "configuration", "show"]
    env = run.call_args.kwargs["env"]
    for name, value in unconfigured_env.items():
        assert env[name] == value
    assert env["OSISM_TEST_MARKER"] == "kept"
    release.assert_called_once_with(cloud_env)
    warnings = [r["message"] for r in loguru_logs if r["level"] == "WARNING"]
    assert warnings == [
        "No credentials configured for cloud 'ac'; running the OpenStack CLI "
        "with the unmodified clouds.yml"
    ]
    assert not any(r["level"] == "ERROR" for r in loguru_logs)


def _run_no_cloud(args, *, cloud_env=None):
    """Like ``_run``, but also mock ``prepare_no_cloud_environment``; return
    ``(result, prepare, prepare_no_cloud, release, run)``."""
    cmd = openstack.Run(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(args)

    if cloud_env is None:
        cloud_env = CloudEnvironment(
            CloudSetup.NOT_CONFIGURED,
            env={"OS_CLIENT_CONFIG_FILE": "/etc/openstack/clouds.yml"},
        )
    prepare = MagicMock()
    prepare_no_cloud = MagicMock(return_value=cloud_env)
    release = MagicMock()
    run = MagicMock()
    run.return_value.returncode = 0

    with patch("osism.tasks.openstack.prepare_cloud_environment", prepare), patch(
        "osism.tasks.openstack.prepare_no_cloud_environment", prepare_no_cloud
    ), patch("osism.tasks.openstack.release_cloud_environment", release), patch(
        "osism.commands.openstack.subprocess.run", run
    ):
        result = cmd.take_action(parsed_args)

    return result, prepare, prepare_no_cloud, release, run


OIDC_ARGS = [
    "--os-auth-type",
    "v3oidcpassword",
    "--os-auth-url",
    "https://keystone.example.invalid/v3",
    "--os-username",
    "alice",
    "--os-password",
    "secret",
    "token",
    "issue",
]


def test_no_cloud_selects_no_profile(monkeypatch, loguru_logs):
    """Calls that bring their own authentication run without a profile: the
    admin profile's password keys would be merged into their options."""
    monkeypatch.setenv("OSISM_TEST_MARKER", "kept")

    result, prepare, prepare_no_cloud, release, run = _run_no_cloud(
        ["--no-cloud", "--"] + OIDC_ARGS
    )

    assert result == 0
    prepare.assert_not_called()
    prepare_no_cloud.assert_called_once_with()
    assert run.call_args.args[0] == ["openstack"] + OIDC_ARGS
    env = run.call_args.kwargs["env"]
    assert env["OS_CLIENT_CONFIG_FILE"] == "/etc/openstack/clouds.yml"
    assert env["OSISM_TEST_MARKER"] == "kept"
    release.assert_called_once_with(prepare_no_cloud.return_value)
    assert not any(r["level"] in ("WARNING", "ERROR") for r in loguru_logs)


@pytest.mark.parametrize(
    "args", [["--cloud", "", "server", "list"], ["--cloud=", "server", "list"]]
)
def test_empty_cloud_is_not_the_default(args):
    """An empty cloud name, e.g. from an unset variable, must not fall back
    to the admin profile."""
    result, prepare, release, run = _run(args, ok=False)

    assert result == 1
    prepare.assert_called_once_with("")
    run.assert_not_called()


def test_no_cloud_forwards_help():
    result, prepare, prepare_no_cloud, release, run = _run_no_cloud(
        ["--no-cloud", "--", "--help"]
    )

    assert result == 0
    assert run.call_args.args[0] == ["openstack", "--help"]


def test_no_cloud_aborts_on_setup_error(loguru_logs):
    result, prepare, prepare_no_cloud, release, run = _run_no_cloud(
        ["--no-cloud", "--", "server", "list"],
        cloud_env=CloudEnvironment(CloudSetup.ERROR),
    )

    assert result == 1
    run.assert_not_called()
    release.assert_called_once_with(prepare_no_cloud.return_value)
    assert [r["message"] for r in loguru_logs if r["level"] == "ERROR"] == [
        "Failed to set up cloud environment"
    ]


def test_no_cloud_rejects_passed_through_os_cloud():
    result, prepare, prepare_no_cloud, release, run = _run_no_cloud(
        ["--no-cloud", "--", "--os-cloud", "other", "server", "list"]
    )

    assert result == 1
    prepare_no_cloud.assert_not_called()
    run.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        ["--cloud", "demo", "--no-cloud", "--", "server", "list"],
        ["--no-cloud", "--cloud=demo", "server", "list"],
    ],
    ids=["cloud-first", "no-cloud-first"],
)
def test_cloud_and_no_cloud_are_exclusive(args):
    cmd = openstack.Run(MagicMock(), MagicMock())

    with pytest.raises(SystemExit) as excinfo:
        cmd.get_parser("test").parse_args(args)

    assert excinfo.value.code == 2


def test_no_cloud_from_wrapper_argv():
    """The exact argv the /usr/local/bin/openstack wrapper emits when no
    cloud is named, through the real ``osism`` entry point."""
    from osism.main import main

    run = MagicMock()
    run.return_value.returncode = 0
    with patch("osism.tasks.openstack.prepare_cloud_environment") as prepare, patch(
        "osism.tasks.openstack.prepare_no_cloud_environment",
        return_value=CloudEnvironment(CloudSetup.NOT_CONFIGURED),
    ), patch("osism.tasks.openstack.release_cloud_environment"), patch(
        "osism.commands.openstack.subprocess.run", run
    ):
        result = main(["openstack", "--no-cloud", "--", "--debug", "server", "list"])

    assert result == 0
    prepare.assert_not_called()
    assert run.call_args.args[0] == ["openstack", "--debug", "server", "list"]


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
    the arguments first; return the cloud that was prepared and what reaches
    the ``openstack`` CLI."""
    from osism.main import main

    run = MagicMock()
    run.return_value.returncode = 0
    with patch(
        "osism.tasks.openstack.prepare_cloud_environment",
        return_value=_cloud_env(),
    ) as prepare, patch("osism.tasks.openstack.release_cloud_environment"), patch(
        "osism.commands.openstack.subprocess.run", run
    ):
        result = main(argv)

    assert result == 0
    prepare.assert_called_once()
    return prepare.call_args.args[0], run.call_args.args[0][3:]


@pytest.mark.parametrize(
    "argv, cloud, forwarded",
    [
        (
            ["openstack", "--", "--debug", "server", "list"],
            "admin",
            ["--debug", "server", "list"],
        ),
        (
            ["openstack", "--", "server", "list", "--help"],
            "admin",
            ["server", "list", "--help"],
        ),
        (
            ["openstack", "server", "show", "--", "-weird-name"],
            "admin",
            ["server", "show", "--", "-weird-name"],
        ),
        (["openstack", "--", "--version"], "admin", ["--version"]),
        (
            ["openstack", "--", "--log-file", "/tmp/osc.log", "server", "list"],
            "admin",
            ["--log-file", "/tmp/osc.log", "server", "list"],
        ),
        # The exact argv the /usr/local/bin/openstack wrapper emits.
        (
            ["openstack", "--cloud", "foo", "--", "server", "list"],
            "foo",
            ["server", "list"],
        ),
        (["openstack", "--"], "admin", []),
    ],
    ids=[
        "debug",
        "help",
        "openstack-separator",
        "version",
        "log-file",
        "wrapper-cloud",
        "wrapper-bare",
    ],
)
def test_app_level_forwarding(argv, cloud, forwarded):
    assert _main(argv) == (cloud, forwarded)


def test_app_global_option_without_separator_is_consumed():
    # Documents the cliff behaviour the separator works around.
    assert _main(["openstack", "--debug", "server", "list"]) == (
        "admin",
        ["server", "list"],
    )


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
