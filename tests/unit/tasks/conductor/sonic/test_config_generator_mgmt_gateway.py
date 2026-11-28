# SPDX-License-Identifier: Apache-2.0

"""Unit tests for ``_get_mgmt_gateway_override`` in ``config_generator``."""

from types import SimpleNamespace

import pytest

from osism.tasks.conductor.sonic.config_generator import _get_mgmt_gateway_override

pytestmark = pytest.mark.usefixtures("reset_config_generator_caches")


def _device_with_gateway(value):
    return SimpleNamespace(
        name="leaf-1", config_context={"_segment_mgmt_gateway_ipv4": value}
    )


def _messages(logs, level):
    return [record["message"] for record in logs if record["level"] == level]


def test_get_mgmt_gateway_override_returns_address(loguru_logs):
    device = _device_with_gateway("10.42.0.254")

    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) == "10.42.0.254"

    assert _messages(loguru_logs, "WARNING") == []
    infos = _messages(loguru_logs, "INFO")
    assert len(infos) == 1
    assert (
        "Using _segment_mgmt_gateway_ipv4 10.42.0.254 as mgmt default gateway "
        "for SONiC device leaf-1"
    ) in infos[0]


@pytest.mark.parametrize("value", ["10.42.0.254/24", "  10.42.0.254  "])
def test_get_mgmt_gateway_override_strips_prefix_length_and_whitespace(value):
    device = _device_with_gateway(value)

    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) == "10.42.0.254"


@pytest.mark.parametrize(
    "device",
    [
        pytest.param(SimpleNamespace(name="leaf-1"), id="no-attribute"),
        pytest.param(
            SimpleNamespace(name="leaf-1", config_context=None), id="context-none"
        ),
        pytest.param(
            SimpleNamespace(name="leaf-1", config_context={}), id="context-empty"
        ),
        pytest.param(_device_with_gateway(None), id="value-none"),
        pytest.param(_device_with_gateway(""), id="value-empty"),
        pytest.param(_device_with_gateway("   "), id="value-blank"),
    ],
)
def test_get_mgmt_gateway_override_unset_returns_none_silently(device, loguru_logs):
    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) is None

    assert _messages(loguru_logs, "WARNING") == []


@pytest.mark.parametrize(
    "value",
    [
        "not-an-ip",
        "10.42.0.300",
        "fe80::1",
        "2001:db8::1/64",
        42,  # ip_interface(42) would parse as 0.0.0.42
        True,
        ["10.42.0.254"],
        {"address": "10.42.0.254"},
    ],
    ids=repr,
)
def test_get_mgmt_gateway_override_unusable_value_returns_none_and_warns(
    value, loguru_logs
):
    device = _device_with_gateway(value)

    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) is None

    warnings = _messages(loguru_logs, "WARNING")
    assert len(warnings) == 1
    assert "_segment_mgmt_gateway_ipv4" in warnings[0]
    assert repr(value) in warnings[0]
    assert "leaf-1" in warnings[0]
    assert "using the MetalBox IP as mgmt gateway" in warnings[0]


@pytest.mark.parametrize(
    "value, prefix_len, reason",
    [
        ("10.42.0.5", 24, "the OOB IP of the switch itself"),
        ("10.42.0.5/24", 24, "the OOB IP of the switch itself"),
        ("10.42.0.5", 31, "the OOB IP of the switch itself"),
        ("10.42.0.0", 24, "the network address of the OOB network 10.42.0.0/24"),
        ("10.42.0.255", 24, "the broadcast address of the OOB network 10.42.0.0/24"),
        ("10.42.0.4", 30, "the network address of the OOB network 10.42.0.4/30"),
        ("10.42.0.7", 30, "the broadcast address of the OOB network 10.42.0.4/30"),
        ("0.0.0.0", 24, "the unspecified address"),
        ("127.0.0.1", 24, "a loopback address"),
        ("127.255.255.254", 24, "a loopback address"),
        ("224.0.0.1", 24, "a multicast address"),
        ("239.255.255.255", 24, "a multicast address"),
        ("255.255.255.255", 24, "the limited broadcast address"),
    ],
)
def test_get_mgmt_gateway_override_impossible_next_hop_returns_none_and_warns(
    value, prefix_len, reason, loguru_logs
):
    device = _device_with_gateway(value)

    assert _get_mgmt_gateway_override(device, "10.42.0.5", prefix_len) is None

    # Exactly one warning: the "may be unreachable" one must not show up too
    warnings = _messages(loguru_logs, "WARNING")
    assert len(warnings) == 1
    assert (
        f"Ignoring _segment_mgmt_gateway_ipv4 value {value!r} for device leaf-1: "
        f"{reason}; using the MetalBox IP as mgmt gateway"
    ) in warnings[0]


@pytest.mark.parametrize(
    "value, oob_ip",
    [
        pytest.param("10.42.0.4", "10.42.0.5", id="lower-peer"),
        pytest.param("10.42.0.5", "10.42.0.4", id="upper-peer"),
    ],
)
def test_get_mgmt_gateway_override_slash_31_peer_is_accepted(
    value, oob_ip, loguru_logs
):
    device = _device_with_gateway(value)

    assert _get_mgmt_gateway_override(device, oob_ip, 31) == value

    assert _messages(loguru_logs, "WARNING") == []


def test_get_mgmt_gateway_override_link_local_in_oob_network_is_accepted(loguru_logs):
    device = _device_with_gateway("169.254.0.1")

    assert _get_mgmt_gateway_override(device, "169.254.0.5", 16) == "169.254.0.1"

    assert _messages(loguru_logs, "WARNING") == []


def test_get_mgmt_gateway_override_link_local_outside_oob_network_warns_and_returns(
    loguru_logs,
):
    device = _device_with_gateway("169.254.0.1")

    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) == "169.254.0.1"

    warnings = _messages(loguru_logs, "WARNING")
    assert len(warnings) == 1
    assert "is outside the OOB network 10.42.0.0/24" in warnings[0]


def test_get_mgmt_gateway_override_outside_oob_network_warns_and_returns(loguru_logs):
    device = _device_with_gateway("192.0.2.1")

    assert _get_mgmt_gateway_override(device, "10.42.0.5", 24) == "192.0.2.1"

    warnings = _messages(loguru_logs, "WARNING")
    assert len(warnings) == 1
    assert "is outside the OOB network 10.42.0.0/24" in warnings[0]


def test_get_mgmt_gateway_override_ipv6_oob_network_warns_and_returns(loguru_logs):
    device = _device_with_gateway("10.42.0.254")

    assert _get_mgmt_gateway_override(device, "2001:db8::5", 64) == "10.42.0.254"

    warnings = _messages(loguru_logs, "WARNING")
    assert len(warnings) == 1
    assert "is outside the OOB network 2001:db8::/64" in warnings[0]
