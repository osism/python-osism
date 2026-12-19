# SPDX-License-Identifier: Apache-2.0

"""Tests for the per-call OpenStack client configuration of
``osism/tasks/openstack.py`` against real files.

``prepare_cloud_environment`` writes the generated ``clouds.yaml`` and an
empty ``secure.yaml`` into a private directory under ``CLOUD_ENV_DIR`` and
hands both over through ``OS_CLIENT_CONFIG_FILE``/``OS_CLIENT_SECURE_FILE``.
These tests point the module constants at a config tree under ``tmp_path``
and check the files, their modes and the absence of side effects. They do not
use the shared ``mock_os`` fixture: the real ``os`` is the point.
"""

import os
import stat

import pytest
import yaml

from osism.tasks import openstack as openstack_tasks
from osism.tasks.openstack import CloudEnvironment, CloudPasswordError, CloudSetup

# Captured before the ``config`` fixture replaces it
real_load_cloud_password = openstack_tasks.load_cloud_password

VAULT_HEADER = "$ANSIBLE_VAULT;1.1;AES256\n6162636465\n3031323334\n"
ENV_VARS = ("OS_CLIENT_CONFIG_FILE", "OS_CLIENT_SECURE_FILE")


def _clouds(*names):
    return {
        "clouds": {
            name: {"auth": {"username": name, "auth_url": "http://keystone"}}
            for name in names
        }
    }


@pytest.fixture
def config(tmp_path, mocker, monkeypatch):
    """A config tree under ``tmp_path`` with ``clouds.yaml`` for ``admin`` and
    ``other``; ``load_cloud_password`` (``config.load``) answers from
    ``config.passwords``."""
    config_dir = tmp_path / "etc-openstack"
    config_dir.mkdir()
    shm = tmp_path / "shm"
    shm.mkdir()
    (config_dir / "clouds.yaml").write_text(yaml.safe_dump(_clouds("admin", "other")))

    passwords = {"admin": "s3cret"}
    mocker.patch.object(openstack_tasks, "OPENSTACK_CONFIG_DIR", str(config_dir))
    mocker.patch.object(
        openstack_tasks,
        "SECURE_FILES",
        (str(config_dir / "secure.yml"), str(config_dir / "secure.yaml")),
    )
    mocker.patch.object(openstack_tasks, "SECRETS_FILE", str(tmp_path / "secrets.yml"))
    mocker.patch.object(openstack_tasks, "CLOUD_ENV_DIR", str(shm))
    load = mocker.patch.object(
        openstack_tasks, "load_cloud_password", side_effect=passwords.get
    )
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    class Config:
        pass

    cfg = Config()
    cfg.root = tmp_path
    cfg.dir = config_dir
    cfg.shm = shm
    cfg.passwords = passwords
    cfg.load = load
    return cfg


def _mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def _load(path):
    with open(path) as f:
        return yaml.safe_load(f)


def _snapshot(root, exclude):
    """Every file under ``root`` outside ``exclude`` with its content."""
    result = {}
    for dirpath, dirnames, filenames in os.walk(root):
        if os.path.commonpath([dirpath, exclude]) == str(exclude):
            continue
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                result[path] = f.read()
    return result


# ---------------------------------------------------------------------------
# prepare_cloud_environment / release_cloud_environment
# ---------------------------------------------------------------------------


def test_password_config_lives_in_private_dir(config):
    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    try:
        assert cloud_env.status is CloudSetup.READY
        assert cloud_env.ok
        assert cloud_env.password == "s3cret"
        tmpdir = cloud_env.tmpdir
        assert os.path.dirname(tmpdir) == str(config.shm)
        assert os.path.basename(tmpdir).startswith("osism-openstack-")
        assert _mode(tmpdir) == 0o700

        clouds = cloud_env.env["OS_CLIENT_CONFIG_FILE"]
        secure = cloud_env.env["OS_CLIENT_SECURE_FILE"]
        assert clouds == os.path.join(tmpdir, "clouds.yaml")
        assert secure == os.path.join(tmpdir, "secure.yaml")
        assert _mode(clouds) == 0o600
        assert _mode(secure) == 0o600
        assert _load(clouds)["clouds"]["admin"]["auth"]["password"] == "s3cret"
        assert _load(clouds)["clouds"]["admin"]["auth"]["username"] == "admin"
        assert _load(secure) == {}
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)


@pytest.mark.parametrize("source", ["clouds.yml", "clouds.yaml"])
def test_clouds_yml_and_yaml_sources(config, source):
    (config.dir / "clouds.yaml").unlink()
    (config.dir / source).write_text(yaml.safe_dump(_clouds("admin")))

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    try:
        assert cloud_env.ok
        clouds = cloud_env.env["OS_CLIENT_CONFIG_FILE"]
        assert os.path.basename(clouds) == "clouds.yaml"
        assert _load(clouds)["clouds"]["admin"]["auth"]["password"] == "s3cret"
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)


def test_profile_without_auth_section_gets_one(config):
    (config.dir / "clouds.yaml").write_text(
        yaml.safe_dump({"clouds": {"admin": {"region_name": "RegionOne"}}})
    )

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    try:
        assert _load(cloud_env.env["OS_CLIENT_CONFIG_FILE"])["clouds"]["admin"] == {
            "region_name": "RegionOne",
            "auth": {"password": "s3cret"},
        }
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)


def test_overlapping_calls_keep_their_own_password(config):
    config.passwords.update({"admin": "pw-a", "other": "pw-b"})

    env_a = openstack_tasks.prepare_cloud_environment("admin")
    env_b = openstack_tasks.prepare_cloud_environment("other")

    try:
        assert env_a.tmpdir != env_b.tmpdir
        clouds_a = _load(env_a.env["OS_CLIENT_CONFIG_FILE"])
        clouds_b = _load(env_b.env["OS_CLIENT_CONFIG_FILE"])
        assert clouds_a["clouds"]["admin"]["auth"]["password"] == "pw-a"
        assert clouds_b["clouds"]["other"]["auth"]["password"] == "pw-b"

        openstack_tasks.release_cloud_environment(env_a)

        assert not os.path.exists(env_a.tmpdir)
        assert os.path.exists(env_b.env["OS_CLIENT_CONFIG_FILE"])
        assert os.path.exists(env_b.env["OS_CLIENT_SECURE_FILE"])
    finally:
        openstack_tasks.release_cloud_environment(env_a)
        openstack_tasks.release_cloud_environment(env_b)


def test_nothing_written_outside_cloud_env_dir(config):
    before = _snapshot(config.root, config.shm)
    cwd = os.getcwd()
    environ = dict(os.environ)

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    try:
        assert cloud_env.ok
        assert _snapshot(config.root, config.shm) == before
        assert os.getcwd() == cwd
        assert dict(os.environ) == environ
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)


def test_release_removes_dir(config):
    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    openstack_tasks.release_cloud_environment(cloud_env)

    assert not os.path.exists(cloud_env.tmpdir)
    assert os.listdir(config.shm) == []


def test_release_is_idempotent(config):
    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    openstack_tasks.release_cloud_environment(cloud_env)
    openstack_tasks.release_cloud_environment(cloud_env)
    openstack_tasks.release_cloud_environment(CloudEnvironment(CloudSetup.ERROR))

    assert os.listdir(config.shm) == []


@pytest.mark.parametrize("secure", ["secure.yml", "secure.yaml"])
def test_fallback_points_at_original_files(config, secure):
    config.passwords.clear()
    (config.dir / secure).write_text(
        yaml.safe_dump({"clouds": {"admin": {"auth": {"password": "x"}}}})
    )

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.READY
    assert cloud_env.password is None
    assert cloud_env.tmpdir is None
    assert cloud_env.env == {
        "OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml"),
        "OS_CLIENT_SECURE_FILE": str(config.dir / secure),
    }
    assert os.listdir(config.shm) == []


def test_fallback_without_clouds_file_names_only_secure_file(config):
    config.passwords.clear()
    (config.dir / "clouds.yaml").unlink()
    (config.dir / "secure.yml").write_text("clouds: {}\n")

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.ok
    assert cloud_env.env == {"OS_CLIENT_SECURE_FILE": str(config.dir / "secure.yml")}


def test_fallback_skips_encrypted_secure_yml(config, loguru_logs):
    config.passwords.clear()
    (config.dir / "secure.yml").write_text(VAULT_HEADER)
    (config.dir / "secure.yaml").write_text("clouds: {}\n")

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.ok
    assert cloud_env.env["OS_CLIENT_SECURE_FILE"] == str(config.dir / "secure.yaml")
    assert any(
        r["level"] == "WARNING" and "vault-encrypted" in r["message"]
        for r in loguru_logs
    )


def test_no_credentials_is_not_configured(config, loguru_logs):
    config.passwords.clear()

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert not cloud_env.ok
    assert cloud_env.message == openstack_tasks.no_credentials_message("admin")
    assert cloud_env.password is None
    assert cloud_env.env == {"OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml")}
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []
    # Whether this is an error is the caller's call
    assert not any(r["level"] == "ERROR" for r in loguru_logs)


def test_no_credentials_without_clouds_file(config):
    config.passwords.clear()
    (config.dir / "clouds.yaml").unlink()

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert cloud_env.env == {}
    assert cloud_env.tmpdir is None


@pytest.mark.parametrize("name", ["secure.yml", "secure.yaml"])
def test_encrypted_secure_file_is_hidden(config, name):
    config.passwords.clear()
    (config.dir / name).write_text(VAULT_HEADER)

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    try:
        assert cloud_env.status is CloudSetup.NOT_CONFIGURED
        tmpdir = cloud_env.tmpdir
        assert os.path.dirname(tmpdir) == str(config.shm)
        assert _mode(tmpdir) == 0o700
        secure = cloud_env.env["OS_CLIENT_SECURE_FILE"]
        assert secure == os.path.join(tmpdir, "secure.yaml")
        assert _mode(secure) == 0o600
        assert _load(secure) == {}
        assert cloud_env.env["OS_CLIENT_CONFIG_FILE"] == str(config.dir / "clouds.yaml")
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)

    assert os.listdir(config.shm) == []


def test_hiding_encrypted_secure_file_fails_cleanly(config, mocker, loguru_logs):
    config.passwords.clear()
    (config.dir / "secure.yml").write_text(VAULT_HEADER)
    mocker.patch.object(
        openstack_tasks.yaml, "safe_dump", side_effect=OSError("disk full")
    )

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.ERROR
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []
    assert any(
        r["level"] == "ERROR" and "Failed to set up cloud environment" in r["message"]
        for r in loguru_logs
    )


VAULT_ERROR = (
    "Cannot decrypt secrets.yml: the Ansible vault password is not available. "
    "Run 'osism set vault password'."
)


def test_vault_error_is_error(config, loguru_logs):
    config.load.side_effect = CloudPasswordError(VAULT_ERROR)

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.ERROR
    assert cloud_env.env == {}
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []
    assert any(
        r["level"] == "ERROR" and r["message"] == VAULT_ERROR for r in loguru_logs
    )


def test_vault_error_falls_back_to_plain_secure_file(config, mocker, loguru_logs):
    """A legacy manager whose vault password is gone (e.g. after a container
    recreate) keeps working from its plain secure.yml."""
    config.load.side_effect = real_load_cloud_password
    (config.root / "secrets.yml").write_text(VAULT_HEADER)
    (config.dir / "secure.yml").write_text("clouds: {}\n")
    vault = mocker.patch.object(
        openstack_tasks.utils,
        "get_ansible_vault_password",
        side_effect=ValueError("Ansible vault password is not set in Redis"),
    )

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    vault.assert_called_once_with()
    assert cloud_env.status is CloudSetup.READY
    assert cloud_env.password is None
    assert cloud_env.env == {
        "OS_CLIENT_SECURE_FILE": str(config.dir / "secure.yml"),
        "OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml"),
    }
    assert cloud_env.tmpdir is None
    assert any(
        r["level"] == "WARNING" and "osism set vault password" in r["message"]
        for r in loguru_logs
    )
    assert not any(r["level"] == "ERROR" for r in loguru_logs)


@pytest.mark.parametrize("cloud", [None, ""], ids=["none", "empty"])
def test_missing_cloud_is_an_error(config, loguru_logs, cloud):
    cloud_env = openstack_tasks.prepare_cloud_environment(cloud)

    assert cloud_env.status is CloudSetup.ERROR
    config.load.assert_not_called()
    assert any("No cloud parameter provided" in r["message"] for r in loguru_logs)


def test_password_without_clouds_file_is_ready_for_sdk_use(config):
    (config.dir / "clouds.yaml").unlink()

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.READY
    assert cloud_env.password == "s3cret"
    assert cloud_env.env == {}
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []


def test_missing_profile_is_not_configured(config, loguru_logs):
    config.passwords["absent"] = "pw"

    cloud_env = openstack_tasks.prepare_cloud_environment("absent")

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert cloud_env.message == (
        f"Cloud profile 'absent' not found in {config.dir / 'clouds.yaml'}"
    )
    assert cloud_env.password is None
    assert cloud_env.env == {"OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml")}
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []
    # The caller decides whether to report it
    assert not any(r["level"] in ("WARNING", "ERROR") for r in loguru_logs)


def test_missing_profile_hides_encrypted_secure_file(config):
    config.passwords["absent"] = "pw"
    (config.dir / "secure.yml").write_text(VAULT_HEADER)

    cloud_env = openstack_tasks.prepare_cloud_environment("absent")

    try:
        assert cloud_env.status is CloudSetup.NOT_CONFIGURED
        assert _load(cloud_env.env["OS_CLIENT_SECURE_FILE"]) == {}
        assert os.path.dirname(cloud_env.env["OS_CLIENT_SECURE_FILE"]) == (
            cloud_env.tmpdir
        )
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)


def test_missing_profile_keeps_plain_secure_file(config):
    """The profile may live in a plain secure.yml, which openstacksdk merges
    into clouds.yaml: hand both over unchanged."""
    config.passwords["absent"] = "pw"
    (config.dir / "secure.yml").write_text("clouds: {}\n")

    cloud_env = openstack_tasks.prepare_cloud_environment("absent")

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert cloud_env.env == {
        "OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml"),
        "OS_CLIENT_SECURE_FILE": str(config.dir / "secure.yml"),
    }
    assert cloud_env.tmpdir is None


def test_write_failure_removes_dir(config, mocker, loguru_logs):
    mocker.patch.object(
        openstack_tasks.yaml, "safe_dump", side_effect=OSError("disk full")
    )

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.ERROR
    assert cloud_env.env == {}
    assert os.listdir(config.shm) == []
    assert any(
        r["level"] == "ERROR" and "Failed to set up cloud environment" in r["message"]
        for r in loguru_logs
    )


# ---------------------------------------------------------------------------
# prepare_no_cloud_environment
# ---------------------------------------------------------------------------


def test_no_cloud_uses_unmodified_config(config, loguru_logs):
    cloud_env = openstack_tasks.prepare_no_cloud_environment()

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert cloud_env.password is None
    assert cloud_env.env == {"OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml")}
    assert cloud_env.tmpdir is None
    # No password is looked up, so secrets.yml is never decrypted
    config.load.assert_not_called()
    assert os.listdir(config.shm) == []
    assert not any(r["level"] in ("WARNING", "ERROR") for r in loguru_logs)


def test_no_cloud_without_clouds_file(config):
    (config.dir / "clouds.yaml").unlink()

    cloud_env = openstack_tasks.prepare_no_cloud_environment()

    assert cloud_env.status is CloudSetup.NOT_CONFIGURED
    assert cloud_env.env == {}


def test_no_cloud_keeps_plain_secure_file(config):
    (config.dir / "secure.yml").write_text("clouds: {}\n")

    cloud_env = openstack_tasks.prepare_no_cloud_environment()

    assert cloud_env.env == {
        "OS_CLIENT_CONFIG_FILE": str(config.dir / "clouds.yaml"),
        "OS_CLIENT_SECURE_FILE": str(config.dir / "secure.yml"),
    }
    assert cloud_env.tmpdir is None


@pytest.mark.parametrize("name", ["secure.yml", "secure.yaml"])
def test_no_cloud_hides_encrypted_secure_file(config, name):
    (config.dir / name).write_text(VAULT_HEADER)

    cloud_env = openstack_tasks.prepare_no_cloud_environment()

    try:
        assert cloud_env.status is CloudSetup.NOT_CONFIGURED
        secure = cloud_env.env["OS_CLIENT_SECURE_FILE"]
        assert os.path.dirname(secure) == cloud_env.tmpdir
        assert os.path.dirname(cloud_env.tmpdir) == str(config.shm)
        assert _load(secure) == {}
        assert cloud_env.env["OS_CLIENT_CONFIG_FILE"] == str(config.dir / "clouds.yaml")
    finally:
        openstack_tasks.release_cloud_environment(cloud_env)

    assert os.listdir(config.shm) == []
    config.load.assert_not_called()


def test_no_cloud_hiding_fails_cleanly(config, mocker, loguru_logs):
    (config.dir / "secure.yml").write_text(VAULT_HEADER)
    mocker.patch.object(
        openstack_tasks.yaml, "safe_dump", side_effect=OSError("disk full")
    )

    cloud_env = openstack_tasks.prepare_no_cloud_environment()

    assert cloud_env.status is CloudSetup.ERROR
    assert os.listdir(config.shm) == []
    assert [r["message"] for r in loguru_logs if r["level"] == "ERROR"] == [
        "Failed to set up cloud environment: disk full"
    ]


# ---------------------------------------------------------------------------
# setup_cloud_environment / cleanup_cloud_environment (compatibility shim)
# ---------------------------------------------------------------------------


def test_shim_sets_and_restores_process_env(config, monkeypatch):
    monkeypatch.setenv("OS_CLIENT_SECURE_FILE", "/before")
    cwd = os.getcwd()

    password, temp_files, original_cwd, success = (
        openstack_tasks.setup_cloud_environment("admin")
    )

    assert success is True
    assert password == "s3cret"
    assert original_cwd == cwd
    assert os.getcwd() == cwd
    [cloud_env] = temp_files
    assert os.environ["OS_CLIENT_CONFIG_FILE"] == cloud_env.env["OS_CLIENT_CONFIG_FILE"]
    assert os.environ["OS_CLIENT_SECURE_FILE"] == cloud_env.env["OS_CLIENT_SECURE_FILE"]
    assert _load(os.environ["OS_CLIENT_SECURE_FILE"]) == {}

    openstack_tasks.cleanup_cloud_environment(temp_files, original_cwd)

    assert os.environ["OS_CLIENT_SECURE_FILE"] == "/before"
    assert "OS_CLIENT_CONFIG_FILE" not in os.environ
    assert not os.path.exists(cloud_env.tmpdir)
    assert os.getcwd() == cwd


def test_shim_releases_on_error(config, mocker):
    mocker.patch.object(
        openstack_tasks.yaml, "safe_dump", side_effect=OSError("disk full")
    )
    release = mocker.spy(openstack_tasks, "release_cloud_environment")
    environ = dict(os.environ)
    cwd = os.getcwd()

    result = openstack_tasks.setup_cloud_environment("admin")

    assert result == (None, [], cwd, False)
    release.assert_called_once()
    assert dict(os.environ) == environ
    assert os.listdir(config.shm) == []


def test_shim_rejects_not_configured(config, loguru_logs):
    config.passwords.clear()
    (config.dir / "secure.yml").write_text(VAULT_HEADER)
    environ = dict(os.environ)
    cwd = os.getcwd()

    result = openstack_tasks.setup_cloud_environment("admin-system")

    assert result == (None, [], cwd, False)
    assert dict(os.environ) == environ
    assert os.listdir(config.shm) == []
    assert any(
        r["level"] == "ERROR"
        and r["message"] == openstack_tasks.no_credentials_message("admin-system")
        for r in loguru_logs
    )


def test_shim_names_missing_profile_not_password(config, loguru_logs):
    """With the password set, the operator is told the profile is missing,
    not to set a password that is already there."""
    config.passwords["absent"] = "pw"
    environ = dict(os.environ)

    result = openstack_tasks.setup_cloud_environment("absent")

    assert result[3] is False
    assert dict(os.environ) == environ
    errors = [r["message"] for r in loguru_logs if r["level"] == "ERROR"]
    assert errors == [
        f"Cloud profile 'absent' not found in {config.dir / 'clouds.yaml'}"
    ]
    assert not any("Set 'os_password_" in r["message"] for r in loguru_logs)


def test_cleanup_ignores_plain_paths_and_keeps_cwd(config, tmp_path):
    leftover = tmp_path / "leftover"
    leftover.write_text("x")
    cwd = os.getcwd()

    openstack_tasks.cleanup_cloud_environment([str(leftover)], "/nonexistent")

    assert leftover.exists()
    assert os.getcwd() == cwd
