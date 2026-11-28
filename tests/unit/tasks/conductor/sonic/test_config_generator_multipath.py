# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the BGP multipath limits of the default VRF in
``config_generator``: ``_parse_bgp_max_paths``,
``_get_conductor_bgp_max_paths``, ``_get_bgp_max_paths`` and their use in
``_add_default_vrf_configuration``.

The limits resolve per device and per field from ``sonic_parameters`` in the
device's custom fields, then ``_segment_bgp_*`` in its config context, then
``settings.SONIC_BGP_MAX_PATHS``, then ``DEFAULT_BGP_MAX_PATHS``.

``reset_config_generator_caches`` matters here: the conductor-wide value is
validated once and cached until ``clear_all_caches`` runs.
"""

from types import SimpleNamespace

import pytest

from osism.tasks.conductor.sonic import config_generator
from osism.tasks.conductor.sonic.config_generator import (
    BGP_MAX_PATHS_FIELDS,
    DEFAULT_VRF_BGP_GLOBALS_AF,
    _add_default_vrf_configuration,
    _get_bgp_max_paths,
    _get_conductor_bgp_max_paths,
    _parse_bgp_max_paths,
    clear_all_caches,
)

from ._config_generator_helpers import make_base_config

pytestmark = pytest.mark.usefixtures("reset_config_generator_caches")


@pytest.fixture(autouse=True)
def conductor_setting_at_default(mocker):
    """Pin the conductor-wide value, so no test depends on its environment.

    Tests that need another value patch it again on top of this one.
    """
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "2")


def _device(**attrs):
    """Build a device; custom_fields and config_context are added per test."""
    fields = {"id": 1, "name": "leaf-1", "primary_ip4": None, "primary_ip6": None}
    fields.update(attrs)
    return SimpleNamespace(**fields)


def _sonic_parameters(**params):
    return {"custom_fields": {"sonic_parameters": params}}


def _messages(records, level):
    return [record["message"] for record in records if record["level"] == level]


def _invalid(label, shown):
    return (
        f"Ignoring invalid {label} value {shown} for device leaf-1: "
        "expected an integer from 1 to 256"
    )


def _invalid_conductor_setting(shown):
    return (
        f"Ignoring invalid SONIC_BGP_MAX_PATHS value {shown}: "
        "expected an integer from 1 to 256, using 2 instead"
    )


# Longer than the 4300 digits int() converts, so an unbounded parser raises
# ValueError on these instead of rejecting them. Leading zeros count towards
# that limit as well.
TOO_MANY_DIGITS = "9" * 4301
TOO_MANY_LEADING_ZEROS = "0" * 4300 + "4"


# ---------------------------------------------------------------------------
# _parse_bgp_max_paths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (1, 1),
        (2, 2),
        (256, 256),
        ("4", 4),
        (" 8 ", 8),
        ("0004", 4),
        ("0256", 256),
        pytest.param(TOO_MANY_LEADING_ZEROS, 4, id="4300 zeros and 4"),
    ],
)
def test_parse_bgp_max_paths_accepts(value, expected):
    assert _parse_bgp_max_paths(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        0,
        257,
        -1,
        4.0,
        "",
        "   ",
        "abc",
        "4.0",
        "-1",
        "0",
        "0000",
        "257",
        "0257",
        "1000",
        pytest.param(TOO_MANY_DIGITS, id="4301 digits"),
        [4],
        {"value": 4},
    ],
    ids=repr,
)
def test_parse_bgp_max_paths_rejects(value):
    assert _parse_bgp_max_paths(value) is None


# ---------------------------------------------------------------------------
# _get_bgp_max_paths: source order
# ---------------------------------------------------------------------------


def test_get_bgp_max_paths_uses_conductor_default(loguru_logs):
    """Without a NetBox source the default of SONIC_BGP_MAX_PATHS applies.

    DEFAULT_BGP_MAX_PATHS is only reached when that setting is invalid; see
    the invalid-conductor-setting tests below.
    """
    device = _device()

    for field in BGP_MAX_PATHS_FIELDS:
        assert _get_bgp_max_paths(device, field) == "2"
    assert _messages(loguru_logs, "WARNING") == []


def test_get_bgp_max_paths_uses_conductor_setting(mocker):
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "8")
    device = _device()

    for field in BGP_MAX_PATHS_FIELDS:
        assert _get_bgp_max_paths(device, field) == "8"


def test_get_bgp_max_paths_segment_overrides_conductor_setting(mocker):
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "8")
    device = _device(config_context={"_segment_bgp_max_ebgp_paths": 4})

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "4"
    assert _get_bgp_max_paths(device, "max_ibgp_paths") == "8"


def test_get_bgp_max_paths_device_overrides_segment():
    device = _device(
        **_sonic_parameters(max_ebgp_paths=16),
        config_context={"_segment_bgp_max_ebgp_paths": 4},
    )

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "16"


def test_get_bgp_max_paths_fields_resolve_independently():
    device = _device(
        **_sonic_parameters(max_ebgp_paths=16),
        config_context={"_segment_bgp_max_ibgp_paths": 4},
    )

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "16"
    assert _get_bgp_max_paths(device, "max_ibgp_paths") == "4"


@pytest.mark.parametrize("value", [4, "4"], ids=repr)
def test_get_bgp_max_paths_accepts_int_and_digit_string(value):
    device = _device(**_sonic_parameters(max_ebgp_paths=value))

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "4"


# ---------------------------------------------------------------------------
# _get_bgp_max_paths: unset and invalid sources
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "attrs",
    [
        {"custom_fields": None},
        {"custom_fields": {}},
        {"custom_fields": {"sonic_parameters": None}},
        {"custom_fields": {"sonic_parameters": {}}},
        {"custom_fields": {"sonic_parameters": {"max_ebgp_paths": None}}},
        {"config_context": None},
        {"config_context": {}},
        {"config_context": {"_segment_bgp_max_ebgp_paths": None}},
    ],
    ids=repr,
)
def test_get_bgp_max_paths_unset_sources_are_silent(attrs, loguru_logs):
    device = _device(**attrs)

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "2"
    assert _messages(loguru_logs, "WARNING") == []


@pytest.mark.parametrize(
    "value, shown",
    [
        (True, "True"),
        (0, "0"),
        (257, "257"),
        ("abc", "'abc'"),
        ("", "''"),
        (4.0, "4.0"),
        ([4], "[4]"),
        pytest.param(TOO_MANY_DIGITS, repr(TOO_MANY_DIGITS), id="4301 digits"),
    ],
    ids=repr,
)
def test_get_bgp_max_paths_invalid_device_value_falls_back_to_segment(
    value, shown, loguru_logs
):
    device = _device(
        **_sonic_parameters(max_ebgp_paths=value),
        config_context={"_segment_bgp_max_ebgp_paths": 4},
    )

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "4"
    assert _messages(loguru_logs, "WARNING") == [
        _invalid("sonic_parameters.max_ebgp_paths", shown)
    ]


def test_get_bgp_max_paths_invalid_segment_value_falls_back_to_conductor_setting(
    mocker, loguru_logs
):
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "8")
    device = _device(config_context={"_segment_bgp_max_ibgp_paths": 0})

    assert _get_bgp_max_paths(device, "max_ibgp_paths") == "8"
    assert _messages(loguru_logs, "WARNING") == [
        _invalid("_segment_bgp_max_ibgp_paths", "0")
    ]


@pytest.mark.parametrize(
    "value, shown",
    [
        ("", "''"),
        ("abc", "'abc'"),
        ("0", "'0'"),
        ("257", "'257'"),
        pytest.param(TOO_MANY_DIGITS, repr(TOO_MANY_DIGITS), id="4301 digits"),
    ],
    ids=repr,
)
def test_get_bgp_max_paths_invalid_conductor_setting_falls_back_to_builtin_default(
    value, shown, mocker, loguru_logs
):
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", value)
    device = _device()

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "2"
    assert _messages(loguru_logs, "WARNING") == [_invalid_conductor_setting(shown)]


def test_get_bgp_max_paths_invalid_conductor_setting_warns_once_per_sync_run(
    mocker, loguru_logs
):
    """One global misconfiguration is one warning, not one per device and field.

    clear_all_caches runs at the start and at the end of sync_sonic, so the
    next run reports the value again.
    """
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "")
    devices = [_device(id=number, name=f"leaf-{number}") for number in range(1, 41)]

    for device in devices:
        for field in BGP_MAX_PATHS_FIELDS:
            assert _get_bgp_max_paths(device, field) == "2"

    assert _messages(loguru_logs, "WARNING") == [_invalid_conductor_setting("''")]

    clear_all_caches()
    assert _get_bgp_max_paths(devices[0], "max_ebgp_paths") == "2"

    assert _messages(loguru_logs, "WARNING") == [_invalid_conductor_setting("''")] * 2


def test_get_bgp_max_paths_invalid_conductor_setting_is_silent_when_overridden(
    mocker, loguru_logs
):
    """The conductor setting is not looked at while a NetBox source applies."""
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "abc")
    device = _device(config_context={"_segment_bgp_max_ebgp_paths": 4})

    assert _get_bgp_max_paths(device, "max_ebgp_paths") == "4"
    assert _messages(loguru_logs, "WARNING") == []


def test_get_conductor_bgp_max_paths_reads_setting_once(mocker):
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "8")
    assert _get_conductor_bgp_max_paths() == 8

    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "16")
    assert _get_conductor_bgp_max_paths() == 8

    clear_all_caches()
    assert _get_conductor_bgp_max_paths() == 16


@pytest.mark.parametrize(
    "attrs, expected",
    [
        (
            _sonic_parameters(max_ebgp_paths=16),
            "Using max_ebgp_paths=16 from sonic_parameters.max_ebgp_paths "
            "for device leaf-1",
        ),
        (
            {"config_context": {"_segment_bgp_max_ebgp_paths": 4}},
            "Using max_ebgp_paths=4 from _segment_bgp_max_ebgp_paths "
            "for device leaf-1",
        ),
    ],
    ids=["device", "segment"],
)
def test_get_bgp_max_paths_logs_source_at_debug(attrs, expected, loguru_logs):
    _get_bgp_max_paths(_device(**attrs), "max_ebgp_paths")

    assert _messages(loguru_logs, "DEBUG") == [expected]


def test_get_bgp_max_paths_propagates_read_errors():
    """A failing NetBox read must reach the per-device handler in sync_sonic."""

    class UnreachableDevice:
        name = "leaf-1"
        custom_fields = None

        @property
        def config_context(self):
            raise RuntimeError("netbox down")

    with pytest.raises(RuntimeError, match="netbox down"):
        _get_bgp_max_paths(UnreachableDevice(), "max_ebgp_paths")


# ---------------------------------------------------------------------------
# _add_default_vrf_configuration
# ---------------------------------------------------------------------------


def test_add_default_vrf_configuration_applies_limits_to_unicast_afs():
    config = make_base_config()
    device = _device(**_sonic_parameters(max_ebgp_paths=8, max_ibgp_paths=4))

    _add_default_vrf_configuration(config, device)

    assert config["BGP_GLOBALS_AF"]["default|ipv4_unicast"] == {
        "ibgp_equal_cluster_length": "false",
        "max_ebgp_paths": "8",
        "max_ibgp_paths": "4",
        "route_flap_dampen": "false",
    }
    assert config["BGP_GLOBALS_AF"]["default|ipv6_unicast"] == {
        "ibgp_equal_cluster_length": "false",
        "max_ebgp_paths": "8",
        "max_ibgp_paths": "4",
    }
    l2vpn_evpn = config["BGP_GLOBALS_AF"]["default|l2vpn_evpn"]
    assert "max_ebgp_paths" not in l2vpn_evpn
    assert "max_ibgp_paths" not in l2vpn_evpn


def test_add_default_vrf_configuration_limits_not_shared_across_devices():
    overridden = make_base_config()
    _add_default_vrf_configuration(
        overridden, _device(**_sonic_parameters(max_ebgp_paths=8, max_ibgp_paths=4))
    )
    plain = make_base_config()
    _add_default_vrf_configuration(plain, _device(id=2, name="leaf-2"))

    assert overridden["BGP_GLOBALS_AF"]["default|ipv4_unicast"]["max_ebgp_paths"] == "8"
    for af_name in ("ipv4_unicast", "ipv6_unicast"):
        entry = plain["BGP_GLOBALS_AF"][f"default|{af_name}"]
        assert entry["max_ebgp_paths"] == "2"
        assert entry["max_ibgp_paths"] == "2"
    assert "max_ebgp_paths" not in DEFAULT_VRF_BGP_GLOBALS_AF["ipv4_unicast"]
    assert "max_ibgp_paths" not in DEFAULT_VRF_BGP_GLOBALS_AF["ipv4_unicast"]
