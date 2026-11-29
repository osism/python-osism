# SPDX-License-Identifier: Apache-2.0

import re
from unittest.mock import MagicMock, patch

import pytest
from ansible.errors import AnsibleError
from ansible.parsing.vault import VaultLib

from osism.tasks.conductor.utils import (
    DELETE_SENTINEL,
    _get_conductor_redfish_address,
    _get_conductor_redfish_credentials,
    VaultDecryptError,
    _is_secret_key,
    deep_compare,
    deep_decrypt,
    deep_merge,
    get_redfish_access,
    get_redfish_connection,
    load_yaml_file,
)

# ---------------------------------------------------------------------------
# deep_compare
# ---------------------------------------------------------------------------


def test_deep_compare_identical_dicts_leaves_updates_empty():
    a = {"x": 1, "y": "two"}
    b = {"x": 1, "y": "two"}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {}


def test_deep_compare_records_missing_key_in_b():
    a = {"x": 1, "y": 2}
    b = {"x": 1}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"y": 2}


def test_deep_compare_records_changed_scalar_value():
    a = {"x": 1}
    b = {"x": 2}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"x": 1}


def test_deep_compare_records_nested_difference():
    a = {"outer": {"inner": "new", "same": 1}}
    b = {"outer": {"inner": "old", "same": 1}}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"outer": {"inner": "new"}}


def test_deep_compare_drops_empty_nested_branch():
    a = {"outer": {"inner": "same"}, "other": "diff"}
    b = {"outer": {"inner": "same"}, "other": "same"}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"other": "diff"}
    assert "outer" not in updates


def test_deep_compare_empty_a_leaves_updates_untouched():
    updates = {"preexisting": "value"}

    deep_compare({}, {"x": 1}, updates)

    assert updates == {"preexisting": "value"}


def test_deep_compare_records_none_value_when_key_missing_in_b():
    a = {"x": None}
    b = {}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"x": None}


def test_deep_compare_records_list_value_difference():
    a = {"items": [1, 2, 3]}
    b = {"items": [1, 2]}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"items": [1, 2, 3]}


def test_deep_compare_nested_key_missing_from_b_records_whole_subtree():
    a = {"outer": {"inner": "val", "other": 1}}
    b = {}
    updates = {}

    deep_compare(a, b, updates)

    assert updates == {"outer": {"inner": "val", "other": 1}}


# ---------------------------------------------------------------------------
# deep_merge
# ---------------------------------------------------------------------------


def test_deep_merge_disjoint_keys_kept():
    a = {"x": 1}
    b = {"y": 2}

    deep_merge(a, b)

    assert a == {"x": 1, "y": 2}


def test_deep_merge_overlapping_scalar_b_wins():
    a = {"x": 1}
    b = {"x": 2}

    deep_merge(a, b)

    assert a == {"x": 2}


def test_deep_merge_recurses_into_nested_dicts():
    a = {"outer": {"keep": 1, "shared": "old"}}
    b = {"outer": {"shared": "new", "added": 2}}

    deep_merge(a, b)

    assert a == {"outer": {"keep": 1, "shared": "new", "added": 2}}


def test_deep_merge_dict_overwritten_by_scalar():
    a = {"x": {"nested": 1}}
    b = {"x": "scalar"}

    deep_merge(a, b)

    assert a == {"x": "scalar"}


def test_deep_merge_scalar_overwritten_by_dict():
    a = {"x": 1}
    b = {"x": {"nested": 2}}

    deep_merge(a, b)

    assert a == {"x": {"nested": 2}}


def test_deep_merge_delete_sentinel_removes_key():
    a = {"x": 1, "y": 2}
    b = {"x": DELETE_SENTINEL}

    deep_merge(a, b)

    assert a == {"y": 2}


def test_deep_merge_delete_sentinel_for_missing_key_is_noop():
    a = {"y": 2}
    b = {"x": DELETE_SENTINEL}

    deep_merge(a, b)

    assert a == {"y": 2}


def test_deep_merge_mutates_a_in_place_and_leaves_b_unchanged():
    a = {"x": 1}
    b = {"y": 2, "nested": {"inner": 3}}
    b_snapshot = {"y": 2, "nested": {"inner": 3}}

    result = deep_merge(a, b)

    assert result is None
    assert a == {"x": 1, "y": 2, "nested": {"inner": 3}}
    assert b == b_snapshot


def test_deep_merge_empty_b_leaves_a_unchanged():
    a = {"x": 1}

    deep_merge(a, {})

    assert a == {"x": 1}


def test_deep_merge_delete_removes_nested_dict_value():
    a = {"x": {"nested": 1}}
    b = {"x": DELETE_SENTINEL}

    deep_merge(a, b)

    assert a == {}


# ---------------------------------------------------------------------------
# deep_decrypt
# ---------------------------------------------------------------------------


def _make_vault(encrypted_values=None, decrypt_map=None, decrypt_errors=None):
    """Build a VaultLib mock that recognises specific encrypted strings."""
    encrypted_values = set(encrypted_values or [])
    decrypt_map = decrypt_map or {}
    decrypt_errors = decrypt_errors or {}

    vault = MagicMock(spec=VaultLib)

    def _is_encrypted(value):
        return value in encrypted_values

    def _decrypt(value):
        if value in decrypt_errors:
            raise decrypt_errors[value]
        return decrypt_map[value]

    vault.is_encrypted.side_effect = _is_encrypted
    vault.decrypt.side_effect = _decrypt
    return vault


def test_deep_decrypt_none_returns_without_calling_vault():
    vault = MagicMock(spec=VaultLib)

    deep_decrypt(None, vault)

    vault.is_encrypted.assert_not_called()
    vault.decrypt.assert_not_called()


def test_deep_decrypt_dict_replaces_encrypted_string():
    vault = _make_vault(
        encrypted_values=["enc-token"],
        decrypt_map={"enc-token": b"  plaintext  "},
    )
    data = {"secret": "enc-token"}

    deep_decrypt(data, vault)

    assert data == {"secret": "plaintext"}


def test_deep_decrypt_dict_leaves_plaintext_untouched():
    vault = _make_vault()
    data = {"name": "alice"}

    deep_decrypt(data, vault)

    assert data == {"name": "alice"}
    vault.decrypt.assert_not_called()


def test_deep_decrypt_recurses_into_nested_dict():
    vault = _make_vault(
        encrypted_values=["enc"],
        decrypt_map={"enc": b"plain"},
    )
    data = {"outer": {"inner": "enc"}}

    deep_decrypt(data, vault)

    assert data == {"outer": {"inner": "plain"}}


def test_deep_decrypt_recurses_into_nested_list():
    vault = _make_vault(
        encrypted_values=["enc"],
        decrypt_map={"enc": b"plain"},
    )
    data = {"items": ["enc", "kept"]}

    deep_decrypt(data, vault)

    assert data == {"items": ["plain", "kept"]}


def test_deep_decrypt_top_level_list_replaces_encrypted_strings():
    vault = _make_vault(
        encrypted_values=["enc-1", "enc-2"],
        decrypt_map={"enc-1": b"plain-1\n", "enc-2": b"  plain-2"},
    )
    data = ["enc-1", "literal", "enc-2"]

    deep_decrypt(data, vault)

    assert data == ["plain-1", "literal", "plain-2"]


def test_deep_decrypt_dict_value_decrypt_failure_raises_with_path():
    vault = _make_vault(
        encrypted_values=["broken"],
        decrypt_errors={"broken": AnsibleError("bad signature")},
    )
    data = {"outer": {"a": "broken"}}

    with pytest.raises(VaultDecryptError, match=re.escape("'secrets.outer.a'")):
        deep_decrypt(data, vault, "secrets")


def test_deep_decrypt_list_element_decrypt_failure_raises_with_index():
    vault = _make_vault(
        encrypted_values=["broken"],
        decrypt_errors={"broken": AnsibleError("bad signature")},
    )
    data = ["ok", "broken"]

    with pytest.raises(VaultDecryptError, match="'1'.*bad signature"):
        deep_decrypt(data, vault)


def test_deep_decrypt_decrypts_the_rest_before_raising():
    vault = _make_vault(
        encrypted_values=["broken", "ok", "also-broken"],
        decrypt_map={"ok": b"clear"},
        decrypt_errors={
            "broken": AnsibleError("bad signature"),
            "also-broken": AnsibleError("bad signature"),
        },
    )
    data = {"a": "broken", "b": "ok", "c": ["also-broken"]}

    with pytest.raises(VaultDecryptError, match=re.escape("'a', 'c.0': bad signature")):
        deep_decrypt(data, vault)

    assert data == {"a": "broken", "b": "clear", "c": ["also-broken"]}


def test_deep_decrypt_strips_whitespace_after_decode():
    vault = _make_vault(
        encrypted_values=["enc"],
        decrypt_map={"enc": b"\n  value with trailing space   \n"},
    )
    data = {"k": "enc"}

    deep_decrypt(data, vault)

    assert data == {"k": "value with trailing space"}


def test_deep_decrypt_deeply_nested_mixed_structures():
    vault = _make_vault(
        encrypted_values=["e1", "e2"],
        decrypt_map={"e1": b"p1", "e2": b"p2"},
    )
    data = {"a": [{"b": "e1"}, ["e2", "literal"]]}

    deep_decrypt(data, vault)

    assert data == {"a": [{"b": "p1"}, ["p2", "literal"]]}


# ---------------------------------------------------------------------------
# _is_secret_key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [42, None, b"password", 1.5, ("password",)])
def test_is_secret_key_non_string_returns_false(value):
    assert _is_secret_key(value) is False


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "PASSWORD",
        "db_password",
        "secret",
        "client_secret",
        "SECRET_KEY",
        "ironic_osism_foo",
        "IRONIC_OSISM_BAR",
        "user_password_hash",
    ],
)
def test_is_secret_key_matches(key):
    assert _is_secret_key(key) is True


@pytest.mark.parametrize(
    "key",
    [
        "username",
        "host",
        "ironic_other",
        "ironic",
        "osism_ironic_foo",
        "",
    ],
)
def test_is_secret_key_does_not_match(key):
    assert _is_secret_key(key) is False


# ---------------------------------------------------------------------------
# load_yaml_file
# ---------------------------------------------------------------------------


def test_load_yaml_file_missing_path_returns_none(tmp_path):
    assert load_yaml_file(str(tmp_path / "does-not-exist.yml")) is None


def test_load_yaml_file_parses_plain_yaml(tmp_path):
    path = tmp_path / "plain.yml"
    path.write_text("foo:\n  bar: 1\n")

    assert load_yaml_file(str(path)) == {"foo": {"bar": 1}}


def test_load_yaml_file_empty_file_returns_none(tmp_path):
    path = tmp_path / "empty.yml"
    path.write_text("")

    assert load_yaml_file(str(path)) is None


def test_load_yaml_file_malformed_yaml_returns_none(tmp_path):
    path = tmp_path / "bad.yml"
    path.write_text("foo: [unterminated\n")

    assert load_yaml_file(str(path)) is None


def test_load_yaml_file_oserror_returns_none(tmp_path):
    path = tmp_path / "exists.yml"
    path.write_text("foo: 1\n")

    real_open = open

    def _failing_open(file, *args, **kwargs):
        if str(file) == str(path):
            raise OSError("simulated failure")
        return real_open(file, *args, **kwargs)

    with patch("builtins.open", side_effect=_failing_open):
        assert load_yaml_file(str(path)) is None


def test_load_yaml_file_directory_returns_none(tmp_path):
    directory = tmp_path / "dir.yml"
    directory.mkdir()

    assert load_yaml_file(str(directory)) is None


def test_load_yaml_file_decrypts_vault_encrypted_file(tmp_path):
    path = tmp_path / "encrypted.yml"
    path.write_bytes(b"$ANSIBLE_VAULT;1.1;AES256\nciphertext\n")

    fake_vault = MagicMock()
    fake_vault.decrypt.return_value = b"foo:\n  bar: 1\n"

    with patch("osism.tasks.conductor.utils.get_vault", return_value=fake_vault):
        result = load_yaml_file(str(path))

    assert result == {"foo": {"bar": 1}}
    fake_vault.decrypt.assert_called_once()


def test_load_yaml_file_encrypted_decrypt_failure_returns_none(tmp_path):
    path = tmp_path / "encrypted.yml"
    path.write_bytes(b"$ANSIBLE_VAULT;1.1;AES256\nciphertext\n")

    fake_vault = MagicMock()
    fake_vault.decrypt.side_effect = AnsibleError("bad password")

    with patch("osism.tasks.conductor.utils.get_vault", return_value=fake_vault):
        assert load_yaml_file(str(path)) is None


def test_load_yaml_file_does_not_call_get_vault_for_plain_file(tmp_path):
    path = tmp_path / "plain.yml"
    path.write_text("foo: 1\n")

    with patch("osism.tasks.conductor.utils.get_vault") as get_vault:
        result = load_yaml_file(str(path))

    assert result == {"foo": 1}
    get_vault.assert_not_called()


# ---------------------------------------------------------------------------
# _get_conductor_redfish_credentials / _get_conductor_redfish_address
#
# _prepare_node_attributes returns a (node_attributes, template_vars) tuple.
# Both helpers must unpack it before indexing into node_attributes; treating
# the tuple as a dict makes the "driver_info" membership test fall through and
# silently drops the conductor credential/address fallback.
# ---------------------------------------------------------------------------


def _patch_prepare(node_attributes, template_vars=None):
    """Patch _prepare_node_attributes to return the tuple it produces."""
    return patch(
        "osism.tasks.conductor.ironic._prepare_node_attributes",
        return_value=(node_attributes, template_vars or {}),
    )


def test_get_conductor_redfish_credentials_returns_username_and_password():
    node_attributes = {
        "driver": "redfish",
        "driver_info": {
            "redfish_username": "admin",
            "redfish_password": "s3cret",
        },
    }

    with _patch_prepare(node_attributes, {"ignored": "template_vars"}):
        assert _get_conductor_redfish_credentials(object()) == ("admin", "s3cret")


def test_get_conductor_redfish_credentials_none_device_returns_none_pair():
    assert _get_conductor_redfish_credentials(None) == (None, None)


def test_get_conductor_redfish_credentials_non_redfish_driver_returns_none_pair():
    node_attributes = {
        "driver": "ipmi",
        "driver_info": {"ipmi_username": "root", "ipmi_password": "calvin"},
    }

    with _patch_prepare(node_attributes):
        assert _get_conductor_redfish_credentials(object()) == (None, None)


def test_get_conductor_redfish_credentials_missing_driver_info_returns_none_pair():
    with _patch_prepare({"driver": "redfish"}):
        assert _get_conductor_redfish_credentials(object()) == (None, None)


def test_get_conductor_redfish_credentials_swallows_exception():
    with patch(
        "osism.tasks.conductor.ironic._prepare_node_attributes",
        side_effect=RuntimeError("boom"),
    ):
        assert _get_conductor_redfish_credentials(object()) == (None, None)


def test_get_conductor_redfish_address_returns_address():
    node_attributes = {
        "driver": "redfish",
        "driver_info": {"redfish_address": "https://bmc.example"},
    }

    with _patch_prepare(node_attributes, {"ignored": "template_vars"}):
        assert _get_conductor_redfish_address(object()) == "https://bmc.example"


def test_get_conductor_redfish_address_none_device_returns_none():
    assert _get_conductor_redfish_address(None) is None


def test_get_conductor_redfish_address_non_redfish_driver_returns_none():
    node_attributes = {
        "driver": "ipmi",
        "driver_info": {"ipmi_address": "1.2.3.4"},
    }

    with _patch_prepare(node_attributes):
        assert _get_conductor_redfish_address(object()) is None


def test_get_conductor_redfish_address_missing_driver_info_returns_none():
    with _patch_prepare({"driver": "redfish"}):
        assert _get_conductor_redfish_address(object()) is None


def test_get_conductor_redfish_address_swallows_exception():
    with patch(
        "osism.tasks.conductor.ironic._prepare_node_attributes",
        side_effect=RuntimeError("boom"),
    ):
        assert _get_conductor_redfish_address(object()) is None


# ---------------------------------------------------------------------------
# get_redfish_access / get_redfish_connection
# ---------------------------------------------------------------------------

CONDUCTOR_UTILS = "osism.tasks.conductor.utils"


@pytest.fixture
def redfish_access(mocker):
    """Replace every source get_redfish_access reads from.

    By default NetBox knows the device, Ironic has no node, and the conductor
    configuration has credentials but no address.
    """
    env = MagicMock()
    env.device = object()
    env.nb.dcim.devices.get.return_value = env.device
    env.node_show.return_value = None
    env.address.return_value = None
    env.credentials.return_value = ("admin", "s3cret")

    mocker.patch("osism.utils.nb", new=env.nb, create=True)
    mocker.patch("osism.tasks.openstack.baremetal_node_show", env.node_show)
    mocker.patch(f"{CONDUCTOR_UTILS}._get_conductor_redfish_address", env.address)
    mocker.patch(
        f"{CONDUCTOR_UTILS}._get_conductor_redfish_credentials", env.credentials
    )
    return env


def test_get_redfish_access_prefers_ironic_address(redfish_access):
    redfish_access.node_show.return_value = {
        "driver_info": {"redfish_address": "https://ironic.example"}
    }
    redfish_access.address.return_value = "https://conductor.example"

    assert get_redfish_access("node-1") == (
        "https://ironic.example",
        "admin",
        "s3cret",
    )


@pytest.mark.parametrize(
    "node_show", [{"return_value": None}, {"side_effect": RuntimeError("boom")}]
)
def test_get_redfish_access_falls_back_to_conductor_address(redfish_access, node_show):
    redfish_access.node_show.configure_mock(**node_show)
    redfish_access.address.return_value = "https://conductor.example"

    base_url, _, _ = get_redfish_access("node-1")

    assert base_url == "https://conductor.example"
    redfish_access.address.assert_called_once_with(redfish_access.device)


def test_get_redfish_access_falls_back_to_hostname(redfish_access):
    base_url, _, _ = get_redfish_access("node-1")

    assert base_url == "https://node-1"


def test_get_redfish_access_without_netbox_has_no_credentials(mocker):
    # The real credential lookup has to cope with the missing device
    mocker.patch("osism.utils.nb", new=None, create=True)
    mocker.patch("osism.tasks.openstack.baremetal_node_show", return_value=None)

    assert get_redfish_access("node-1") == ("https://node-1", None, None)


def test_get_redfish_access_survives_netbox_error(redfish_access, loguru_logs):
    redfish_access.nb.dcim.devices.get.side_effect = RuntimeError("boom")

    assert get_redfish_access("node-1") == ("https://node-1", "admin", "s3cret")

    redfish_access.credentials.assert_called_once_with(None)
    assert any(
        record["level"] == "WARNING"
        and "Could not resolve hostname node-1 via NetBox: boom" in record["message"]
        for record in loguru_logs
    )


def test_get_redfish_access_keeps_passed_credentials(redfish_access):
    assert get_redfish_access("node-1", "root", "calvin") == (
        "https://node-1",
        "root",
        "calvin",
    )
    redfish_access.credentials.assert_not_called()


def test_get_redfish_connection_empty_hostname_returns_none():
    with patch(f"{CONDUCTOR_UTILS}.get_redfish_access") as access:
        assert get_redfish_connection("") is None

    access.assert_not_called()


def test_get_redfish_connection_uses_resolved_access():
    with patch(
        f"{CONDUCTOR_UTILS}.get_redfish_access",
        return_value=("https://bmc.example", "admin", "s3cret"),
    ) as access, patch(f"{CONDUCTOR_UTILS}.sushy") as sushy:
        result = get_redfish_connection("node-1")

    access.assert_called_once_with("node-1", None, None)
    sushy.auth.SessionOrBasicAuth.assert_called_once_with(
        username="admin", password="s3cret"
    )
    sushy.Sushy.assert_called_once_with(
        "https://bmc.example",
        auth=sushy.auth.SessionOrBasicAuth.return_value,
        verify=False,
    )
    assert result is sushy.Sushy.return_value
