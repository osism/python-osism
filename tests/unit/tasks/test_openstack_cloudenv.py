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
from osism.tasks.openstack import CloudEnvironment, CloudSetup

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
    ``other``; passwords come from ``config.passwords``."""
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
    mocker.patch.object(
        openstack_tasks, "get_cloud_password", side_effect=passwords.get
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


def test_no_credentials_is_an_error(config, loguru_logs):
    config.passwords.clear()
    (config.dir / "secure.yml").write_text(VAULT_HEADER)

    cloud_env = openstack_tasks.prepare_cloud_environment("admin-system")

    assert cloud_env.status is CloudSetup.ERROR
    assert not cloud_env.ok
    assert cloud_env.env == {}
    assert cloud_env.tmpdir is None
    assert any(
        r["level"] == "ERROR" and "os_password_admin_system" in r["message"]
        for r in loguru_logs
    )


@pytest.mark.parametrize("cloud", [None, ""], ids=["none", "empty"])
def test_missing_cloud_is_an_error(config, loguru_logs, cloud):
    cloud_env = openstack_tasks.prepare_cloud_environment(cloud)

    assert cloud_env.status is CloudSetup.ERROR
    openstack_tasks.get_cloud_password.assert_not_called()
    assert any("No cloud parameter provided" in r["message"] for r in loguru_logs)


def test_password_without_clouds_file_is_ready_for_sdk_use(config):
    (config.dir / "clouds.yaml").unlink()

    cloud_env = openstack_tasks.prepare_cloud_environment("admin")

    assert cloud_env.status is CloudSetup.READY
    assert cloud_env.password == "s3cret"
    assert cloud_env.env == {}
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []


def test_profile_missing_from_clouds_file_is_an_error(config, loguru_logs):
    config.passwords["absent"] = "pw"

    cloud_env = openstack_tasks.prepare_cloud_environment("absent")

    assert cloud_env.status is CloudSetup.ERROR
    assert cloud_env.tmpdir is None
    assert os.listdir(config.shm) == []
    assert any("not found in clouds config" in r["message"] for r in loguru_logs)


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


def test_cleanup_ignores_plain_paths_and_keeps_cwd(config, tmp_path):
    leftover = tmp_path / "leftover"
    leftover.write_text("x")
    cwd = os.getcwd()

    openstack_tasks.cleanup_cloud_environment([str(leftover)], "/nonexistent")

    assert leftover.exists()
    assert os.getcwd() == cwd
