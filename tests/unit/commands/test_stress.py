# SPDX-License-Identifier: Apache-2.0

from unittest.mock import MagicMock, patch

import pytest

from osism.commands import stress
from osism.tasks.openstack import CloudEnvironment, CloudSetup, no_credentials_message

STRESS_TOOL = "/openstack-simple-stress/openstack_simple_stress/main.py"

CLIENT_ENV = {
    "OS_CLIENT_CONFIG_FILE": "/dev/shm/x/clouds.yaml",
    "OS_CLIENT_SECURE_FILE": "/dev/shm/x/secure.yaml",
}


def _run(args, run_mock=None, setup_success=True, cloud_env=None):
    """Drive OpenStackStress.take_action with the cloud environment mocked;
    return ``(result, run_mock, prepare, release)``."""
    cmd = stress.OpenStackStress(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(args)

    if cloud_env is None and setup_success:
        cloud_env = CloudEnvironment(
            CloudSetup.READY, "pw", dict(CLIENT_ENV), "/dev/shm/x"
        )
    elif cloud_env is None:
        cloud_env = CloudEnvironment(CloudSetup.ERROR)
    prepare = MagicMock(return_value=cloud_env)
    release = MagicMock()
    if run_mock is None:
        run_mock = MagicMock(return_value=MagicMock(returncode=0))
    with patch("osism.tasks.openstack.prepare_cloud_environment", prepare), patch(
        "osism.tasks.openstack.release_cloud_environment", release
    ), patch("osism.commands.stress.subprocess.run", run_mock):
        result = cmd.take_action(parsed_args)
    return result, run_mock, prepare, release


def test_generated_config_is_passed_in_environment(monkeypatch):
    monkeypatch.setenv("OSISM_TEST_MARKER", "kept")

    _, run_mock, _, release = _run([])

    env = run_mock.call_args.kwargs["env"]
    assert env["OS_CLIENT_CONFIG_FILE"] == "/dev/shm/x/clouds.yaml"
    assert env["OS_CLIENT_SECURE_FILE"] == "/dev/shm/x/secure.yaml"
    assert env["OSISM_TEST_MARKER"] == "kept"
    release.assert_called_once()


def test_defaults_pass_only_the_cloud():
    result, run_mock, prepare, _ = _run([])

    assert run_mock.call_args[0][0] == [
        "python3",
        STRESS_TOOL,
        "--cloud",
        "simple-stress",
    ]
    prepare.assert_called_once_with("simple-stress")
    assert result == 0


def test_tool_options_are_forwarded_unchanged():
    args = [
        "--number",
        "5",
        "--profile",
        "acceptance",
        "--no-network",
        "--clean",
        "--yes",
    ]
    _, run_mock, _, _ = _run(args)

    assert run_mock.call_args[0][0][4:] == args


def test_cloud_is_used_for_setup_and_forwarded():
    _, run_mock, prepare, _ = _run(["--cloud", "admin", "--number", "2"])

    prepare.assert_called_once_with("admin")
    assert run_mock.call_args[0][0][2:] == ["--cloud", "admin", "--number", "2"]


def test_separator_is_removed():
    _, run_mock, _, _ = _run(["--number", "3", "--", "--debug", "--help"])

    assert run_mock.call_args[0][0][4:] == ["--number", "3", "--debug", "--help"]


def test_cloud_after_separator_is_rejected():
    cmd = stress.OpenStackStress(MagicMock(), MagicMock())
    with pytest.raises(SystemExit) as exc:
        cmd.get_parser("test").parse_args(["--", "--cloud", "admin"])
    assert exc.value.code == 2


def test_cloud_equals_after_separator_is_rejected():
    cmd = stress.OpenStackStress(MagicMock(), MagicMock())
    with pytest.raises(SystemExit) as exc:
        cmd.get_parser("test").parse_args(["--number", "2", "--", "--cloud=admin"])
    assert exc.value.code == 2


def test_no_interval_is_imposed():
    _, run_mock, _, _ = _run([])

    assert "--interval" not in run_mock.call_args[0][0]


@pytest.mark.parametrize("returncode", [0, 1, 2, 130])
def test_returncode_passed_through(returncode):
    run_mock = MagicMock(return_value=MagicMock(returncode=returncode))
    result, _, prepare, release = _run([], run_mock=run_mock)

    assert result == returncode
    release.assert_called_once_with(prepare.return_value)


def test_tool_not_found_returns_1(loguru_logs):
    run_mock = MagicMock(side_effect=FileNotFoundError())
    result, _, prepare, release = _run([], run_mock=run_mock)

    assert result == 1
    assert any(
        record["level"] == "ERROR" and STRESS_TOOL in record["message"]
        for record in loguru_logs
    )
    release.assert_called_once_with(prepare.return_value)


def test_generic_exception_returns_1():
    run_mock = MagicMock(side_effect=RuntimeError("boom"))
    result, _, prepare, release = _run([], run_mock=run_mock)

    assert result == 1
    release.assert_called_once_with(prepare.return_value)


def test_setup_failure_returns_1():
    result, run_mock, prepare, release = _run([], setup_success=False)

    assert result == 1
    run_mock.assert_not_called()
    release.assert_called_once_with(prepare.return_value)


def test_not_configured_returns_1_naming_the_missing_password(loguru_logs):
    cloud_env = CloudEnvironment(
        CloudSetup.NOT_CONFIGURED,
        message=no_credentials_message("simple-stress"),
    )

    result, run_mock, prepare, release = _run([], cloud_env=cloud_env)

    assert result == 1
    run_mock.assert_not_called()
    release.assert_called_once_with(cloud_env)
    assert any(
        r["level"] == "ERROR"
        and r["message"] == no_credentials_message("simple-stress")
        for r in loguru_logs
    )


def test_release_after_unexpected_exception(mocker):
    cmd = stress.OpenStackStress(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args([])
    prepare = mocker.patch(
        "osism.tasks.openstack.prepare_cloud_environment",
        return_value=CloudEnvironment(CloudSetup.READY, None, dict(CLIENT_ENV)),
    )
    release = mocker.patch("osism.tasks.openstack.release_cloud_environment")
    mocker.patch.object(cmd, "_run", side_effect=KeyboardInterrupt)

    with pytest.raises(KeyboardInterrupt):
        cmd.take_action(parsed_args)

    release.assert_called_once_with(prepare.return_value)


def test_tool_help_skips_cloud_setup():
    result, run_mock, prepare, release = _run(["--", "--help"], setup_success=False)

    prepare.assert_not_called()
    release.assert_not_called()
    assert run_mock.call_args[0][0][4:] == ["--help"]
    assert result == 0


def test_cloud_abbreviation_is_forwarded():
    _, run_mock, prepare, _ = _run(["--clou=admin"])

    prepare.assert_called_once_with("simple-stress")
    assert run_mock.call_args[0][0][2:] == ["--cloud", "simple-stress", "--clou=admin"]
