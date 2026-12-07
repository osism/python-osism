# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the cloud credential/environment helpers of
``osism/tasks/openstack.py``.

Covers ``load_cloud_password``/``get_cloud_password`` (against real secrets
files under ``tmp_path``), ``get_cloud_helpers``, the module-level
two-argument ``get_openstack_connection`` and ``run_openstack_command_with_cloud``.
``prepare_cloud_environment`` and its compatibility shim are tested against
real files in ``test_openstack_cloudenv.py``.

Apart from the secrets file tests, every external effect is mocked: the
helpers never touch the real filesystem because the module-level ``os`` name
binding (plus ``builtins.open``) is patched (see the shared ``mock_os``
fixture in ``conftest.py``). The module-level
``get_openstack_connection(cloud, password)`` is exercised against a patched
``openstack.connect``; ``openstacksdk`` and ``keystoneauth1`` are pinned runtime
dependencies, so their real exception classes are raised instead of stand-ins.
"""

from types import SimpleNamespace
from unittest.mock import call

import keystoneauth1.exceptions
import openstack.exceptions
import pytest

from osism.tasks import openstack as openstack_tasks
from osism.tasks.openstack import CloudEnvironment, CloudSetup

SECRETS_PATH = "/opt/configuration/environments/openstack/secrets.yml"

Unauthorized = keystoneauth1.exceptions.http.Unauthorized
SDKException = openstack.exceptions.SDKException

CLIENT_ENV = {
    "OS_CLIENT_CONFIG_FILE": "/dev/shm/x/clouds.yaml",
    "OS_CLIENT_SECURE_FILE": "/dev/shm/x/secure.yaml",
}


def _missing_options(*dests):
    """Build a real ``MissingRequiredOptions`` whose message names ``dests``."""
    return keystoneauth1.exceptions.auth_plugins.MissingRequiredOptions(
        [SimpleNamespace(dest=dest) for dest in dests]
    )


def _has_log(records, level, substring):
    return any(r["level"] == level and substring in r["message"] for r in records)


def _exists_only(fake_os, *paths):
    """Make the patched ``os.path.exists`` report exactly ``paths`` as present."""
    existing = set(paths)
    fake_os.path.exists.side_effect = lambda path: path in existing


VAULT_HEADER = b"$ANSIBLE_VAULT;1.1;AES256\n6162636465\n"


def _files_with_content(mocker, contents):
    """Patch ``open`` so each path in ``contents`` reads the given bytes."""

    def fake_open(path, mode="r"):
        return mocker.mock_open(read_data=contents.get(path, b""))(path, mode)

    return mocker.patch("builtins.open", side_effect=fake_open)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_connect(mocker, mock_os):
    """Patch ``openstack.connect`` at source; no secure.yml exists by default."""
    return mocker.patch("openstack.connect")


@pytest.fixture
def command_env(mocker):
    """Mock the collaborators of ``run_openstack_command_with_cloud``."""
    ready = CloudEnvironment(CloudSetup.READY, "pw", dict(CLIENT_ENV), "/dev/shm/x")
    prepare = mocker.patch(
        "osism.tasks.openstack.prepare_cloud_environment", return_value=ready
    )
    release = mocker.patch("osism.tasks.openstack.release_cloud_environment")
    run = mocker.patch("osism.tasks.openstack.run_command", return_value=0)
    return SimpleNamespace(prepare=prepare, release=release, run=run, ready=ready)


# ---------------------------------------------------------------------------
# load_cloud_password / get_cloud_password (real files)
# ---------------------------------------------------------------------------

VAULT_PASSWORD = "vault-pw"
# Appears only in the content of broken secrets files: an error message that
# carries it would leak file content (or a PyYAML error quoting it)
MARKER = "zz-content-marker-zz"


# ansible-core is not installed in the unit-test environment
# (tests/conftest.py stubs it), so the vault is faked: an "encrypted" file is
# a vault header naming the password it was encrypted with, then the
# plaintext. The fake decrypts only with that password, which checks that
# load_cloud_password hands the vault password from redis to VaultLib.
FAKE_VAULT_HEADER = b"$ANSIBLE_VAULT;1.1;FAKE;"


class _FakeVaultSecret:
    def __init__(self, password):
        self.password = password


class _FakeVaultLib:
    def __init__(self, secrets=None):
        self.secrets = secrets or []

    def is_encrypted(self, data):
        return bytes(data).startswith(b"$ANSIBLE_VAULT")

    def decrypt(self, data):
        header, _, plaintext = bytes(data).partition(b"\n")
        password = header[len(FAKE_VAULT_HEADER) :]
        if not any(secret.password == password for _, secret in self.secrets):
            raise RuntimeError("Decryption failed (no vault secrets were found)")
        return plaintext


def _encrypt(plaintext, password=VAULT_PASSWORD):
    return FAKE_VAULT_HEADER + password.encode() + b"\n" + plaintext


@pytest.fixture
def secrets_file(tmp_path, mocker):
    """``SECRETS_FILE`` pointed at a path under ``tmp_path`` (not created);
    the vault password is available unless a test changes ``vault``."""
    path = tmp_path / "secrets.yml"
    mocker.patch.object(openstack_tasks, "SECRETS_FILE", str(path))
    mocker.patch.object(openstack_tasks, "VaultLib", _FakeVaultLib)
    mocker.patch.object(openstack_tasks, "VaultSecret", _FakeVaultSecret)
    vault = mocker.patch.object(
        openstack_tasks.utils,
        "get_ansible_vault_password",
        return_value=VAULT_PASSWORD,
    )
    return SimpleNamespace(path=path, vault=vault)


def _write_plain(secrets_file, text):
    secrets_file.path.write_text(text)


def _write_encrypted(secrets_file, text, password=VAULT_PASSWORD):
    secrets_file.path.write_bytes(_encrypt(text.encode(), password))


@pytest.mark.parametrize("cloud", [None, ""], ids=["none", "empty"])
def test_get_cloud_password_requires_cloud(secrets_file, loguru_logs, cloud):
    """A falsy cloud short-circuits with a warning before any file access."""
    _write_plain(secrets_file, "os_password_admin: pw\n")

    assert openstack_tasks.get_cloud_password(cloud) is None

    assert _has_log(loguru_logs, "WARNING", "No cloud parameter provided")


@pytest.mark.parametrize(
    "content",
    [None, "", "# nothing here\n", "os_password_other: pw\n"],
    ids=["missing-file", "empty-file", "only-comment", "missing-key"],
)
def test_load_cloud_password_not_configured(secrets_file, loguru_logs, content):
    if content is not None:
        _write_plain(secrets_file, content)

    assert openstack_tasks.load_cloud_password("admin") is None
    assert openstack_tasks.get_cloud_password("admin") is None

    secrets_file.vault.assert_not_called()
    assert not any(r["level"] in ("WARNING", "ERROR") for r in loguru_logs)


@pytest.mark.parametrize(
    "cloud, content, expected",
    [
        ("admin-system", "os_password_admin_system: pw\n", "pw"),
        ("admin", "os_password_admin: '  hunter2  '\n", "hunter2"),
        ("admin", "os_password_admin: 42\n", "42"),
    ],
    ids=["hyphens", "strip", "coerce"],
)
def test_load_cloud_password_from_plain_file(secrets_file, cloud, content, expected):
    _write_plain(secrets_file, content)

    assert openstack_tasks.load_cloud_password(cloud) == expected
    assert openstack_tasks.get_cloud_password(cloud) == expected
    secrets_file.vault.assert_not_called()


@pytest.mark.parametrize("value", ["''", "'   '", "null"])
def test_load_cloud_password_empty_value(secrets_file, value):
    _write_plain(secrets_file, f"os_password_admin: {value}\n")

    assert openstack_tasks.load_cloud_password("admin") is None


def test_load_cloud_password_from_encrypted_file(secrets_file):
    _write_encrypted(secrets_file, "os_password_admin: s3cret\n")

    assert openstack_tasks.load_cloud_password("admin") == "s3cret"
    secrets_file.vault.assert_called_once_with()


def test_load_cloud_password_rejects_non_identifier_key(secrets_file, loguru_logs):
    """A cloud name producing a non-identifier key is refused with an error."""
    _write_plain(secrets_file, "os_password_admin: pw\n")

    assert openstack_tasks.load_cloud_password("admin system") is None

    assert _has_log(loguru_logs, "ERROR", "Invalid password key format")


def _vault_unavailable(secrets_file):
    _write_encrypted(secrets_file, "os_password_admin: s3cret\n")
    secrets_file.vault.side_effect = ValueError("Ansible vault password is not set")


def _wrong_vault_password(secrets_file):
    _write_encrypted(secrets_file, "os_password_admin: s3cret\n", password="other")


def _invalid_yaml(secrets_file):
    _write_plain(secrets_file, f"os_password_admin: [{MARKER}\n")


def _invalid_encrypted_yaml(secrets_file):
    _write_encrypted(secrets_file, f"os_password_admin: [{MARKER}\n")


def _invalid_date(secrets_file):
    # PyYAML resolves the timestamp and raises ValueError, not YAMLError
    _write_plain(secrets_file, f"os_password_admin: 2026-13-45\n{MARKER}: x\n")


def _not_a_mapping(secrets_file):
    _write_plain(secrets_file, f"- {MARKER}\n")


def _not_valid_utf8(secrets_file):
    secrets_file.path.write_bytes(b"os_password_admin: \xff\xfe" + MARKER.encode())


def _unreadable(secrets_file):
    secrets_file.path.mkdir()


SECRETS_FAILURES = {
    "vault-unavailable": _vault_unavailable,
    "wrong-vault-password": _wrong_vault_password,
    "invalid-yaml": _invalid_yaml,
    "invalid-encrypted-yaml": _invalid_encrypted_yaml,
    "invalid-date": _invalid_date,
    "not-a-mapping": _not_a_mapping,
    "not-utf8": _not_valid_utf8,
    "unreadable": _unreadable,
}


@pytest.mark.parametrize("setup", SECRETS_FAILURES.values(), ids=SECRETS_FAILURES)
def test_load_cloud_password_raises_safe_error(secrets_file, setup):
    setup(secrets_file)

    with pytest.raises(openstack_tasks.CloudPasswordError) as excinfo:
        openstack_tasks.load_cloud_password("admin")

    message = str(excinfo.value)
    assert str(secrets_file.path) in message
    assert MARKER not in message
    assert "s3cret" not in message


def test_load_cloud_password_names_vault_command(secrets_file):
    _vault_unavailable(secrets_file)

    with pytest.raises(openstack_tasks.CloudPasswordError) as excinfo:
        openstack_tasks.load_cloud_password("admin")

    assert str(excinfo.value) == (
        f"Cannot decrypt {secrets_file.path}: the Ansible vault password is "
        "not available. Run 'osism set vault password'."
    )


@pytest.mark.parametrize("setup", SECRETS_FAILURES.values(), ids=SECRETS_FAILURES)
def test_get_cloud_password_logs_error_and_returns_none(
    secrets_file, loguru_logs, setup
):
    setup(secrets_file)

    assert openstack_tasks.get_cloud_password("admin") is None

    errors = [r["message"] for r in loguru_logs if r["level"] == "ERROR"]
    assert any(str(secrets_file.path) in message for message in errors)
    assert not any(MARKER in r["message"] for r in loguru_logs)


def test_no_credentials_message():
    assert openstack_tasks.no_credentials_message("admin-system") == (
        "No credentials found for cloud 'admin-system'. "
        f"Set 'os_password_admin_system' in {SECRETS_PATH}"
    )


# ---------------------------------------------------------------------------
# get_cloud_helpers
# ---------------------------------------------------------------------------


def test_get_cloud_helpers_returns_helper_triple():
    assert openstack_tasks.get_cloud_helpers() == (
        openstack_tasks.setup_cloud_environment,
        openstack_tasks.get_openstack_connection,
        openstack_tasks.cleanup_cloud_environment,
    )


# ---------------------------------------------------------------------------
# get_openstack_connection (module-level two-argument helper)
# ---------------------------------------------------------------------------


def test_connection_with_password(mocker, mock_connect):
    """With a password, ``connect`` gets the auth override and the connection
    is verified by touching ``current_project``."""
    conn = mocker.MagicMock()
    project = mocker.PropertyMock(return_value="proj")
    type(conn).current_project = project
    mock_connect.return_value = conn

    result = openstack_tasks.get_openstack_connection("admin", password="pw")

    mock_connect.assert_called_once_with(cloud="admin", auth={"password": "pw"})
    project.assert_called_once_with()
    assert result is conn


def test_connection_password_fallback_to_secure_yml(mocker, mock_connect, mock_os):
    """``Unauthorized`` with an existing secure.yml retries without the
    password override."""
    mock_os.path.exists.side_effect = lambda p: p == "/etc/openstack/secure.yml"
    fallback_conn = mocker.MagicMock()
    mock_connect.side_effect = [Unauthorized(), fallback_conn]

    result = openstack_tasks.get_openstack_connection("admin", password="wrong")

    assert result is fallback_conn
    assert mock_connect.call_args_list == [
        call(cloud="admin", auth={"password": "wrong"}),
        call(cloud="admin"),
    ]


def test_connection_password_unauthorized_without_secure_yml(mock_connect, loguru_logs):
    """``Unauthorized`` without a secure.yml exits; the error names the
    normalized password key."""
    mock_connect.side_effect = Unauthorized()

    with pytest.raises(SystemExit) as excinfo:
        openstack_tasks.get_openstack_connection("admin-system", password="wrong")

    assert excinfo.value.code == 1
    assert _has_log(loguru_logs, "ERROR", "os_password_admin_system")


def test_connection_password_unauthorized_with_encrypted_secure_yml(
    mocker, mock_connect, mock_os, loguru_logs
):
    """An encrypted secure.yml is no fallback: ``Unauthorized`` exits with
    the ``os_password_<cloud>`` hint instead of retrying."""
    _exists_only(mock_os, "/etc/openstack/secure.yml")
    _files_with_content(mocker, {"/etc/openstack/secure.yml": VAULT_HEADER})
    mock_connect.side_effect = Unauthorized()

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin", password="wrong")

    mock_connect.assert_called_once_with(cloud="admin", auth={"password": "wrong"})
    assert _has_log(loguru_logs, "ERROR", "Check 'os_password_admin'")


def test_connection_password_missing_options(mock_connect, loguru_logs):
    mock_connect.side_effect = _missing_options("auth_url")

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin", password="pw")

    assert _has_log(loguru_logs, "ERROR", "Missing configuration for cloud 'admin'")


def test_connection_password_sdk_error(mock_connect, loguru_logs):
    mock_connect.side_effect = SDKException("boom")

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin", password="pw")

    assert _has_log(loguru_logs, "ERROR", "OpenStack SDK error")


def test_connection_without_password(mocker, mock_connect):
    conn = mocker.MagicMock()
    mock_connect.return_value = conn

    result = openstack_tasks.get_openstack_connection("admin")

    mock_connect.assert_called_once_with(cloud="admin")
    assert result is conn


def test_connection_without_password_missing_password_option(mock_connect, loguru_logs):
    """A ``MissingRequiredOptions`` naming the password produces the specific
    "No password configured" error."""
    mock_connect.side_effect = _missing_options("password")

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin-system")

    assert _has_log(
        loguru_logs, "ERROR", "No password configured for cloud 'admin-system'"
    )
    assert _has_log(loguru_logs, "ERROR", "os_password_admin_system")


def test_connection_without_password_missing_other_option(mock_connect, loguru_logs):
    """Other missing options produce the generic configuration error."""
    mock_connect.side_effect = _missing_options("auth_url")

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin")

    assert _has_log(loguru_logs, "ERROR", "Missing configuration for cloud 'admin'")


def test_connection_without_password_unauthorized(mock_connect, loguru_logs):
    mock_connect.side_effect = Unauthorized()

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin")

    assert _has_log(loguru_logs, "ERROR", "Authentication failed for cloud 'admin'")


def test_connection_without_password_sdk_error(mock_connect, loguru_logs):
    mock_connect.side_effect = SDKException("boom")

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin")

    assert _has_log(loguru_logs, "ERROR", "OpenStack SDK error")


def test_connection_test_failure_after_connect(mocker, mock_connect):
    """``connect`` succeeds but the ``current_project`` probe fails."""
    conn = mocker.MagicMock()
    type(conn).current_project = mocker.PropertyMock(
        side_effect=SDKException("no project")
    )
    mock_connect.return_value = conn

    with pytest.raises(SystemExit):
        openstack_tasks.get_openstack_connection("admin", password="pw")


# ---------------------------------------------------------------------------
# run_openstack_command_with_cloud
# ---------------------------------------------------------------------------


def test_run_openstack_command_with_cloud_delegates(command_env):
    """The generated client config reaches the command environment."""
    result = openstack_tasks.run_openstack_command_with_cloud(
        "req-1",
        "/usr/local/bin/x",
        "admin",
        ["--a", "--b"],
        publish=False,
        locking=True,
        auto_release_time=60,
    )

    command_env.prepare.assert_called_once_with("admin")
    command_env.run.assert_called_once_with(
        "req-1",
        "/usr/local/bin/x",
        CLIENT_ENV,
        "--a",
        "--b",
        publish=False,
        locking=True,
        auto_release_time=60,
        ignore_env=True,
    )
    command_env.release.assert_called_once_with(command_env.ready)
    assert result == 0


def test_run_openstack_command_with_cloud_releases_on_error(command_env):
    """The environment is released even when the command fails."""
    command_env.run.side_effect = RuntimeError("worker died")

    with pytest.raises(RuntimeError):
        openstack_tasks.run_openstack_command_with_cloud("req-1", "/bin/x", "admin", [])

    command_env.release.assert_called_once_with(command_env.ready)


def test_run_openstack_command_with_cloud_aborts_when_not_configured(
    command_env, loguru_logs
):
    """Without credentials the command is not run; the message says where to
    set them, and the environment (possibly with a per-call dir) is released."""
    unconfigured = CloudEnvironment(
        CloudSetup.NOT_CONFIGURED,
        env={"OS_CLIENT_SECURE_FILE": "/dev/shm/y/s"},
        message=openstack_tasks.no_credentials_message("admin-system"),
    )
    command_env.prepare.return_value = unconfigured

    result = openstack_tasks.run_openstack_command_with_cloud(
        "req-1", "/bin/x", "admin-system", []
    )

    assert result == 1
    command_env.run.assert_not_called()
    command_env.release.assert_called_once_with(unconfigured)
    assert _has_log(
        loguru_logs, "ERROR", openstack_tasks.no_credentials_message("admin-system")
    )


def test_run_openstack_command_with_cloud_aborts_on_setup_failure(
    command_env, loguru_logs
):
    """A failed setup short-circuits: the command is never run without
    credentials; the environment is still released."""
    failed = CloudEnvironment(CloudSetup.ERROR)
    command_env.prepare.return_value = failed

    result = openstack_tasks.run_openstack_command_with_cloud(
        "req-1", "/bin/x", "admin", []
    )

    assert result == 1
    command_env.run.assert_not_called()
    command_env.release.assert_called_once_with(failed)
    assert _has_log(loguru_logs, "ERROR", "cloud environment setup failed")


# ---------------------------------------------------------------------------
# _is_vault_encrypted (real files)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content, expected",
    [
        (VAULT_HEADER, True),
        (b"clouds:\n  admin:\n    auth:\n      password: x\n", False),
        (b"", False),
    ],
    ids=["encrypted", "plain", "empty"],
)
def test_is_vault_encrypted(tmp_path, content, expected):
    path = tmp_path / "secure.yml"
    path.write_bytes(content)

    assert openstack_tasks._is_vault_encrypted(str(path)) is expected


def test_is_vault_encrypted_unreadable(tmp_path):
    assert openstack_tasks._is_vault_encrypted(str(tmp_path / "missing")) is False
