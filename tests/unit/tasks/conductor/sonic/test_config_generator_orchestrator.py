# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the SONiC ``config_generator`` orchestrator
(``generate_sonic_config``) and the public cache-clear helpers.

Service-level behavior (metalbox cache, NTP, DNS, log-server, SNMP) lives in
sibling ``test_config_generator_<concern>.py`` files; this file deliberately
leaves their helpers patched so the orchestrator's own glue is exercised in
isolation.
"""

import json
from types import SimpleNamespace

import pytest

from osism.tasks.conductor.sonic import config_generator
from osism.tasks.conductor.sonic.config_generator import (
    DEFAULT_VRF_BGP_GLOBALS,
    DEFAULT_VRF_BGP_GLOBALS_AF,
    DEFAULT_VRF_BGP_GLOBALS_ROUTE_ADVERTISE,
    DEFAULT_VRF_ROUTE_REDISTRIBUTE,
    DEFAULT_VRF_VRF,
    OWNED_TABLE_KEYS,
    TOP_LEVEL_SCAFFOLD_KEYS,
    _add_ctrlplane_acls,
    clear_all_caches,
    clear_metalbox_devices_cache,
    clear_metalbox_ip_cache,
    generate_sonic_config,
    natural_sort_key,
)

from ._config_generator_helpers import make_base_config, patch_base_config

pytestmark = pytest.mark.usefixtures("reset_config_generator_caches")


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def conductor_bgp_max_paths_at_default(mocker):
    """Pin SONIC_BGP_MAX_PATHS, which the default-VRF assertions depend on.

    The setting is read from the environment at import, so a value exported
    in the caller's shell would otherwise change the generated limits.
    """
    mocker.patch.object(config_generator.settings, "SONIC_BGP_MAX_PATHS", "2")


@pytest.fixture
def patch_orchestrator_helpers(mocker):
    """Patch every helper the orchestrator delegates to.

    Returns a ``SimpleNamespace`` exposing each mock so individual tests can
    customize side effects (e.g. swap a ``return_value`` for a non-empty
    ``oob_ip_result``). Each helper is patched at its **import site** in
    ``config_generator`` — patching at the source module would not catch the
    rebound reference the orchestrator already imported.
    """

    def patch(name, **kw):
        return mocker.patch(
            f"osism.tasks.conductor.sonic.config_generator.{name}", **kw
        )

    return SimpleNamespace(
        get_port_config=patch("get_port_config", return_value={}),
        detect_port_channels=patch(
            "detect_port_channels",
            return_value={"portchannels": {}, "member_mapping": {}},
        ),
        detect_breakout_ports=patch(
            "detect_breakout_ports",
            return_value={"breakout_cfgs": {}, "breakout_ports": {}},
        ),
        convert_netbox_interface_to_sonic=patch(
            "convert_netbox_interface_to_sonic",
            side_effect=lambda iface, _device: iface.name,
        ),
        get_speed_from_port_type=patch("get_speed_from_port_type", return_value=None),
        get_connected_interfaces=patch(
            "get_connected_interfaces", return_value=(set(), set())
        ),
        get_device_oob_ip=patch("get_device_oob_ip", return_value=None),
        get_device_vlans=patch("get_device_vlans", return_value={}),
        get_device_loopbacks=patch("get_device_loopbacks", return_value={}),
        get_device_interface_ips=patch("get_device_interface_ips", return_value={}),
        get_device_platform=patch(
            "get_device_platform", return_value="x86_64-generic-r0"
        ),
        get_device_hostname=patch("get_device_hostname", return_value="leaf-1"),
        get_device_mac_address=patch(
            "get_device_mac_address", return_value="aa:bb:cc:dd:ee:ff"
        ),
        _get_vrf_info=patch(
            "_get_vrf_info",
            return_value={"vrfs": {}, "interface_vrf_mapping": {}},
        ),
        _get_transfer_role_ipv4_addresses=patch(
            "_get_transfer_role_ipv4_addresses", return_value={}
        ),
        _add_port_configurations=patch("_add_port_configurations"),
        _add_interface_configurations=patch("_add_interface_configurations"),
        _add_bgp_configurations=patch("_add_bgp_configurations"),
        _add_ntp_configuration=patch("_add_ntp_configuration"),
        _add_dns_configuration=patch("_add_dns_configuration"),
        _add_vlan_configuration=patch("_add_vlan_configuration"),
        _add_loopback_configuration=patch("_add_loopback_configuration"),
        _add_log_server_configuration=patch("_add_log_server_configuration"),
        _add_snmp_configuration=patch("_add_snmp_configuration"),
        _add_ctrlplane_acls=patch("_add_ctrlplane_acls"),
        _add_vrf_configuration=patch("_add_vrf_configuration"),
        _add_portchannel_configuration=patch("_add_portchannel_configuration"),
        get_cached_device_interfaces=patch(
            "get_cached_device_interfaces", return_value=[]
        ),
        _get_metalbox_ip_for_device=patch(
            "_get_metalbox_ip_for_device", return_value="10.0.0.1"
        ),
        calculate_local_asn_from_ipv4=patch(
            "calculate_local_asn_from_ipv4", return_value=4200000001
        ),
    )


@pytest.fixture
def make_orchestrator_device():
    """Build a minimal NetBox-shaped device the orchestrator can consume."""

    def _factory(device_id=1, name="leaf-1", primary_ip4=None, primary_ip6=None):
        return SimpleNamespace(
            id=device_id,
            name=name,
            primary_ip4=primary_ip4,
            primary_ip6=primary_ip6,
        )

    return _factory


def _ip(address):
    """Build a stub for ``device.primary_ip4`` / ``primary_ip6``."""
    return SimpleNamespace(address=address)


# ---------------------------------------------------------------------------
# natural_sort_key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "port_name,expected",
    [
        ("Ethernet0", 0),
        ("Ethernet120", 120),
        ("PortChannel", 0),  # No digits → falls back to 0.
        ("Ethernet1/3/2", 1),  # Picks the first digit run.
        ("", 0),  # Empty string → no match → 0.
    ],
)
def test_natural_sort_key(port_name, expected):
    assert natural_sort_key(port_name) == expected


def test_natural_sort_key_returns_int():
    # Sorting routines depend on a comparable int — pin the type explicitly.
    assert isinstance(natural_sort_key("Ethernet42"), int)


# ---------------------------------------------------------------------------
# generate_sonic_config — required keys / DEVICE_METADATA population
# ---------------------------------------------------------------------------


def test_generate_sonic_config_returns_required_top_level_keys(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "Test-HWSKU")

    # Every scaffold key the production code commits to must be present.
    for key in TOP_LEVEL_SCAFFOLD_KEYS:
        assert key in config


def test_generate_sonic_config_populates_device_metadata_localhost(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_hostname.return_value = "spine-7"
    patch_orchestrator_helpers.get_device_platform.return_value = "x86_64-foo-r0"
    patch_orchestrator_helpers.get_device_mac_address.return_value = "11:22:33:44:55:66"
    device = make_orchestrator_device(name="spine-7")

    config = generate_sonic_config(device, "Custom-HWSKU")

    assert config["DEVICE_METADATA"]["localhost"] == {
        "hostname": "spine-7",
        "hwsku": "Custom-HWSKU",
        "platform": "x86_64-foo-r0",
        "mac": "11:22:33:44:55:66",
    }


def test_generate_sonic_config_preserves_existing_localhost_keys(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Pre-existing ``DEVICE_METADATA.localhost`` keys must survive the update.

    Production base configs ship platform-independent fields under
    ``localhost`` (e.g. ``type=LeafRouter``); ``.update()`` should add /
    overwrite the orchestrator's keys without dropping the rest.
    """
    base = make_base_config()
    base["DEVICE_METADATA"]["localhost"] = {"type": "LeafRouter", "hwsku": "OLD"}
    patch_base_config(mocker, base_config=base)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "NEW-HWSKU")

    assert config["DEVICE_METADATA"]["localhost"]["type"] == "LeafRouter"
    assert config["DEVICE_METADATA"]["localhost"]["hwsku"] == "NEW-HWSKU"


# ---------------------------------------------------------------------------
# generate_sonic_config — base-config loading / deepcopy / fallback
# ---------------------------------------------------------------------------


def test_generate_sonic_config_loads_base_from_configured_path(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """The base config is read from settings.SONIC_BASE_CONFIG_PATH.

    The path is overridable so a generator running outside the conductor image
    (test harness, pip install) can point at the in-repo copy instead of
    silently generating without a base config.
    """
    mocker.patch.object(
        config_generator.settings,
        "SONIC_BASE_CONFIG_PATH",
        "/custom/base/config_db.json",
    )
    opener = patch_base_config(
        mocker, base_config=make_base_config(version="version_4_2_0")
    )
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "Test-HWSKU", config_version=None)

    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_2_0"
    assert opener.call_args_list[0].args[0] == "/custom/base/config_db.json"


def test_generate_sonic_config_warns_when_base_absent(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """A missing base config is a warning, not a debug line.

    Without it the config is missing the DEVICE_METADATA localhost fields the
    generator does not write itself (type, default_config_profile, …) and every
    pass-through table, while TELEMETRY falls back to DEFAULT_GNMI_PORT. What
    the generator writes itself still lands, so the gap is easy to miss
    downstream — the E2E harness generated against no base config for months.
    """
    patch_base_config(mocker, exists=False)
    warning = mocker.patch.object(config_generator.logger, "warning")
    device = make_orchestrator_device()

    generate_sonic_config(device, "Test-HWSKU")

    assert any(
        "not found, starting with empty config" in str(call)
        for call in warning.call_args_list
    )


def test_generate_sonic_config_starts_from_scaffold_when_base_absent(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker, exists=False)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "Test-HWSKU")

    # Scaffold keys exist even though ``open`` was never called.
    for key in TOP_LEVEL_SCAFFOLD_KEYS:
        assert key in config
    assert config["DEVICE_METADATA"]["localhost"]["hwsku"] == "Test-HWSKU"


def test_generate_sonic_config_starts_fresh_when_base_load_raises(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker, exists=True, raise_on_open=OSError("disk on fire"))
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "Test-HWSKU")

    # Scaffold survived the failed load, hostname still made it through.
    assert "DEVICE_METADATA" in config
    assert config["DEVICE_METADATA"]["localhost"]["hwsku"] == "Test-HWSKU"


# ---------------------------------------------------------------------------
# generate_sonic_config — primary-IP / AS routing
# ---------------------------------------------------------------------------


def test_generate_sonic_config_router_id_and_local_asn_from_primary_ip4(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.return_value = 4200045123
    device = make_orchestrator_device(primary_ip4=_ip("192.168.45.123/32"))

    config = generate_sonic_config(device, "Test-HWSKU")

    assert config["BGP_GLOBALS"]["default"]["router_id"] == "192.168.45.123"
    assert config["BGP_GLOBALS"]["default"]["local_asn"] == "4200045123"
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.assert_called_once_with(
        "192.168.45.123"
    )


def test_generate_sonic_config_calculate_asn_value_error_logged_no_local_asn(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """A ``ValueError`` from the AS calculator must be swallowed.

    ``router_id`` should still be set from ``primary_ip4`` and the function
    must return successfully — only ``local_asn`` is omitted.
    """
    patch_base_config(mocker)
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.side_effect = ValueError(
        "bad octet"
    )
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU")

    assert config["BGP_GLOBALS"]["default"]["router_id"] == "10.0.0.1"
    assert "local_asn" not in config["BGP_GLOBALS"]["default"]


def test_generate_sonic_config_router_id_falls_back_to_primary_ip6(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    device = make_orchestrator_device(
        primary_ip4=None, primary_ip6=_ip("2001:db8::1/128")
    )

    config = generate_sonic_config(device, "HWSKU")

    assert config["BGP_GLOBALS"]["default"]["router_id"] == "2001:db8::1"
    # IPv6-only path must not invoke the IPv4 ASN calculator.
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.assert_not_called()
    assert "local_asn" not in config["BGP_GLOBALS"].get("default", {})


def test_generate_sonic_config_no_primary_ip_omits_router_id_and_local_asn(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Edge case: a device without any primary IP (rare in production but
    worth pinning) still gets the default-VRF BGP policy, just without the
    NetBox-derived ``router_id``/``local_asn``."""
    patch_base_config(mocker)
    device = make_orchestrator_device(primary_ip4=None, primary_ip6=None)

    config = generate_sonic_config(device, "HWSKU")

    assert config["BGP_GLOBALS"]["default"] == DEFAULT_VRF_BGP_GLOBALS
    assert "router_id" not in config["BGP_GLOBALS"]["default"]
    assert "local_asn" not in config["BGP_GLOBALS"]["default"]
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.assert_not_called()


def test_generate_sonic_config_device_as_mapping_overrides_calculator(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Spine/superspine devices use a pre-computed group AS — the calculator
    is bypassed entirely so the group's minimum AS wins."""
    patch_base_config(mocker)
    device = make_orchestrator_device(device_id=42, primary_ip4=_ip("192.168.45.99/32"))

    config = generate_sonic_config(device, "HWSKU", device_as_mapping={42: 4200099999})

    assert config["BGP_GLOBALS"]["default"]["local_asn"] == "4200099999"
    patch_orchestrator_helpers.calculate_local_asn_from_ipv4.assert_not_called()


# ---------------------------------------------------------------------------
# generate_sonic_config — OOB / management routing
# ---------------------------------------------------------------------------


def test_generate_sonic_config_populates_mgmt_interface_and_static_route(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = "10.42.0.1"
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["MGMT_INTERFACE"]["eth0"] == {"admin_status": "up"}
    assert "eth0|10.42.0.5/24" in config["MGMT_INTERFACE"]
    assert config["STATIC_ROUTE"]["mgmt|0.0.0.0/0"] == {"nexthop": "10.42.0.1"}
    patch_orchestrator_helpers._get_metalbox_ip_for_device.assert_called_once_with(
        device
    )
    # SNMP receives the OOB IP for SNMP_AGENT_ADDRESS_CONFIG wiring.
    _, _, snmp_oob = patch_orchestrator_helpers._add_snmp_configuration.call_args.args
    assert snmp_oob == "10.42.0.5"


def test_generate_sonic_config_static_route_dropped_on_regen(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Pre-existing ``STATIC_ROUTE`` entries must be dropped on regen.

    Per the ownership model, STATIC_ROUTE is a generated section fully owned
    by the generator: it is reset on each regen, so routes loaded from
    ``/etc/sonic/config_db.json`` (e.g. an operator's custom blackhole or VRF
    route) do not survive. The OOB branch then writes the management default
    route as the only entry.
    """
    base = make_base_config()
    base["STATIC_ROUTE"] = {
        "mgmt|10.0.0.0/8": {"nexthop": "192.0.2.1"},
        "default|198.51.100.0/24": {"blackhole": "true"},
    }
    patch_base_config(mocker, base_config=base)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = "10.42.0.1"
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["STATIC_ROUTE"] == {"mgmt|0.0.0.0/0": {"nexthop": "10.42.0.1"}}


def test_generate_sonic_config_no_oob_ip_leaves_mgmt_empty_and_passes_none(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = None
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["MGMT_INTERFACE"] == {}
    # STATIC_ROUTE was scaffolded but never populated.
    assert "mgmt|0.0.0.0/0" not in config["STATIC_ROUTE"]
    _, _, snmp_oob = patch_orchestrator_helpers._add_snmp_configuration.call_args.args
    assert snmp_oob is None


def test_generate_sonic_config_mgmt_gateway_override_replaces_metalbox_nexthop(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = "10.42.0.1"
    device = make_orchestrator_device()
    device.config_context = {"_segment_mgmt_gateway_ipv4": "10.42.0.254"}

    config = generate_sonic_config(device, "HWSKU")

    assert config["STATIC_ROUTE"] == {"mgmt|0.0.0.0/0": {"nexthop": "10.42.0.254"}}
    patch_orchestrator_helpers._get_metalbox_ip_for_device.assert_not_called()


def test_generate_sonic_config_mgmt_gateway_override_used_without_metalbox(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = None
    device = make_orchestrator_device()
    device.config_context = {"_segment_mgmt_gateway_ipv4": "10.42.0.254"}

    config = generate_sonic_config(device, "HWSKU")

    assert config["STATIC_ROUTE"]["mgmt|0.0.0.0/0"] == {"nexthop": "10.42.0.254"}


def test_generate_sonic_config_invalid_mgmt_gateway_override_falls_back_to_metalbox(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = "10.42.0.1"
    device = make_orchestrator_device()
    device.config_context = {"_segment_mgmt_gateway_ipv4": "not-an-ip"}

    config = generate_sonic_config(device, "HWSKU")

    assert config["STATIC_ROUTE"]["mgmt|0.0.0.0/0"] == {"nexthop": "10.42.0.1"}


def test_generate_sonic_config_no_gateway_and_no_metalbox_keeps_none_nexthop(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Without an override and without a MetalBox IP the route keeps its
    ``None`` next hop, so devices without the key see no config diff."""
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    patch_orchestrator_helpers._get_metalbox_ip_for_device.return_value = None
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["STATIC_ROUTE"]["mgmt|0.0.0.0/0"] == {"nexthop": None}


def test_generate_sonic_config_mgmt_gateway_override_ignored_without_oob_ip(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = None
    device = make_orchestrator_device()
    device.config_context = {"_segment_mgmt_gateway_ipv4": "10.42.0.254"}

    config = generate_sonic_config(device, "HWSKU")

    assert "mgmt|0.0.0.0/0" not in config["STATIC_ROUTE"]
    assert config["MGMT_INTERFACE"] == {}


def test_generate_sonic_config_oob_ip_wires_ctrlplane_acls(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """With an OOB IP the orchestrator delegates the control-plane ACLs
    (#2330) to ``_add_ctrlplane_acls`` with the raw OOB IP and prefix —
    network normalisation is the helper's job."""
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    patch_orchestrator_helpers._add_ctrlplane_acls.assert_called_once_with(
        config, "10.42.0.5", 24
    )


def test_generate_sonic_config_gnmi_port_survives_owned_table_drop_end_to_end(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """End-to-end with the real ACL helper: a TELEMETRY|gnmi|port from the
    base config must reach the generated GNMI_ONLY rule. TELEMETRY is
    read-only while ACL_TABLE/ACL_RULE are owned and dropped up front,
    so this pins the whole flow -- the port is read after the drop and
    emitted into the final output -- which the wiring tests above (helper
    mocked) and the helper unit tests (no orchestrator) only cover
    compositionally."""
    base = make_base_config()
    base["TELEMETRY"] = {"gnmi": {"port": 50051}}
    patch_base_config(mocker, base_config=base)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = ("10.42.0.5", 24)
    # Pass the wired call through to the real helper instead of the fixture
    # mock, keeping every other orchestrator dependency patched.
    patch_orchestrator_helpers._add_ctrlplane_acls.side_effect = _add_ctrlplane_acls
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["ACL_TABLE"]["GNMI_ONLY"]["services"] == ["EXTERNAL_CLIENT"]
    assert config["ACL_RULE"]["GNMI_ONLY|RULE_1"] == {
        "PRIORITY": "9999",
        "PACKET_ACTION": "ACCEPT",
        "SRC_IP": "10.42.0.0/24",
        "IP_TYPE": "IP",
        "L4_DST_PORT": "50051",
    }


def test_generate_sonic_config_no_oob_ip_skips_ctrlplane_acls(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Without an OOB IP no control-plane ACLs are wired and the owned
    ACL_TABLE / ACL_RULE tables stay absent — stale base-config content is
    removed by the up-front owned-table drop, not re-created."""
    base = make_base_config()
    base["ACL_TABLE"] = {"SNMP_ONLY": {"type": "CTRLPLANE"}}
    base["ACL_RULE"] = {"SNMP_ONLY|RULE_1": {"PRIORITY": "9999"}}
    patch_base_config(mocker, base_config=base)
    patch_orchestrator_helpers.get_device_oob_ip.return_value = None
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    patch_orchestrator_helpers._add_ctrlplane_acls.assert_not_called()
    assert "ACL_TABLE" not in config
    assert "ACL_RULE" not in config


# ---------------------------------------------------------------------------
# generate_sonic_config — breakout merge
# ---------------------------------------------------------------------------


def test_generate_sonic_config_merges_breakout_cfgs_and_ports(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    patch_orchestrator_helpers.detect_breakout_ports.return_value = {
        "breakout_cfgs": {"Ethernet0": {"brkout_mode": "4x25G"}},
        "breakout_ports": {"Ethernet0": {"master": "Ethernet0"}},
    }
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["BREAKOUT_CFG"]["Ethernet0"] == {"brkout_mode": "4x25G"}
    assert config["BREAKOUT_PORTS"]["Ethernet0"] == {"master": "Ethernet0"}


def test_generate_sonic_config_breakout_ports_projected_to_master_only(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Declared-mode stash keys must not leak into the owned BREAKOUT_PORTS
    table; only ``{"master": <port>}`` belongs in the device config."""
    patch_base_config(mocker)
    patch_orchestrator_helpers.detect_breakout_ports.return_value = {
        "breakout_cfgs": {"Ethernet0": {"brkout_mode": "2x50G"}},
        "breakout_ports": {
            "Ethernet0": {
                "master": "Ethernet0",
                "declared": True,
                "lanes": "1,2",
                "speed": 50000,
            }
        },
    }
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU")

    assert config["BREAKOUT_PORTS"]["Ethernet0"] == {"master": "Ethernet0"}


# ---------------------------------------------------------------------------
# generate_sonic_config — config_version normalization
# ---------------------------------------------------------------------------


def test_generate_sonic_config_version_short_form_gets_prefix(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU", config_version="4_2_0")

    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_2_0"


def test_generate_sonic_config_version_long_form_kept_as_is(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker)
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU", config_version="version_4_2_0")

    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_2_0"


def test_generate_sonic_config_version_default_when_missing(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker, base_config=make_base_config())
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU", config_version=None)

    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_0_1"


def test_generate_sonic_config_version_existing_in_base_preserved(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    patch_base_config(mocker, base_config=make_base_config(version="version_4_5_0"))
    device = make_orchestrator_device()

    config = generate_sonic_config(device, "HWSKU", config_version=None)

    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_5_0"


# ---------------------------------------------------------------------------
# generate_sonic_config — default-VRF entries
# ---------------------------------------------------------------------------


def test_generate_sonic_config_emits_default_vrf_entries_without_vni_vrfs(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """A device without VNI VRFs still gets the full default-VRF config.

    VRF, the BGP_GLOBALS* tables and ROUTE_REDISTRIBUTE are owned, so whatever
    the base config_db.json carries for the default VRF is dropped on
    regen, and ``_add_vrf_configuration`` only writes entries for the VRFs
    NetBox carries. ``_add_default_vrf_configuration`` therefore emits the
    default-VRF entries — without them the default VRF stops advertising its
    IPv4/IPv6 unicast routes into EVPN, silently blackholing traffic between
    subnets on different leaves, and stops redistributing its connected routes
    into BGP.

    The values are asserted literally rather than against the policy constants,
    so a change to the constants shows up here as a behavior change.
    """
    patch_base_config(mocker)
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU")

    assert config["VRF"] == {"default": {"enabled": "true"}}
    assert config["ROUTE_REDISTRIBUTE"] == {
        "default|connected|bgp|ipv4": {},
        "default|connected|bgp|ipv6": {},
    }
    assert config["BGP_GLOBALS"]["default"] == {
        "always_compare_med": "true",
        "ebgp_requires_policy": "false",
        "external_compare_router_id": "false",
        "fast_external_failover": "true",
        "holdtime": "180",
        "ignore_as_path_length": "false",
        "keepalive": "60",
        "load_balance_mp_relax": "false",
        "log_nbr_state_changes": "true",
        "network_import_check": "true",
        "router_id": "10.0.0.1",
        "local_asn": "4200000001",
    }
    assert config["BGP_GLOBALS_AF"] == {
        "default|ipv4_unicast": {
            "ibgp_equal_cluster_length": "false",
            "max_ebgp_paths": "2",
            "max_ibgp_paths": "2",
            "route_flap_dampen": "false",
        },
        "default|ipv6_unicast": {
            "ibgp_equal_cluster_length": "false",
            "max_ebgp_paths": "2",
            "max_ibgp_paths": "2",
        },
        "default|l2vpn_evpn": {
            "advertise-all-vni": "true",
            "advertise-svi-ip": "true",
            "dad-enabled": "true",
        },
    }
    assert config["BGP_GLOBALS_ROUTE_ADVERTISE"] == {
        "default|L2VPN_EVPN|IPV4_UNICAST": {},
        "default|L2VPN_EVPN|IPV6_UNICAST": {},
    }


def test_generate_sonic_config_default_vrf_policy_not_shared_across_devices(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """The policy constants must be copied into each device's config.

    They are module-level state shared by every device, so emitting them by
    reference would let one device's config (or a caller mutating the returned
    dict) rewrite the policy for every device generated afterwards. The
    constants are read-only views, so the copies must also be plain, mutable
    dicts — the mutations below would raise on a leaked mappingproxy.
    """
    patch_base_config(mocker)
    first = generate_sonic_config(
        make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32")), "HWSKU"
    )
    first["VRF"]["default"]["enabled"] = "false"
    first["BGP_GLOBALS"]["default"]["holdtime"] = "9"
    first["BGP_GLOBALS_AF"]["default|l2vpn_evpn"]["advertise-all-vni"] = "false"

    patch_base_config(mocker)
    second = generate_sonic_config(
        make_orchestrator_device(device_id=2, primary_ip4=_ip("10.0.0.2/32")), "HWSKU"
    )

    assert second["VRF"]["default"]["enabled"] == "true"
    assert second["BGP_GLOBALS"]["default"]["holdtime"] == "180"
    assert second["BGP_GLOBALS_AF"]["default|l2vpn_evpn"]["advertise-all-vni"] == "true"
    assert DEFAULT_VRF_VRF["enabled"] == "true"
    assert DEFAULT_VRF_BGP_GLOBALS["holdtime"] == "180"
    assert DEFAULT_VRF_BGP_GLOBALS_AF["l2vpn_evpn"]["advertise-all-vni"] == "true"


def test_generate_sonic_config_default_vrf_entries_match_policy_constants(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Every policy entry reaches the config under the expected key.

    Complements the literal-value test above: that one pins the values, this
    one pins that no entry is dropped when the constants grow. The generated
    config must also stay JSON-serializable — the policy constants are
    ``MappingProxyType`` views, which ``json.dumps`` rejects, so a copy that
    only detached the outer mapping would surface here.
    """
    patch_base_config(mocker)
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU")

    assert config["VRF"]["default"] == DEFAULT_VRF_VRF
    for af_name, af_attributes in DEFAULT_VRF_BGP_GLOBALS_AF.items():
        expected = dict(af_attributes)
        # Named literally instead of through DEFAULT_VRF_MULTIPATH_AFS, so the
        # limits leaking into another address family fail here.
        if af_name in ("ipv4_unicast", "ipv6_unicast"):
            expected.update(max_ebgp_paths="2", max_ibgp_paths="2")
        assert config["BGP_GLOBALS_AF"][f"default|{af_name}"] == expected
    for advertise_key in DEFAULT_VRF_BGP_GLOBALS_ROUTE_ADVERTISE:
        assert config["BGP_GLOBALS_ROUTE_ADVERTISE"][f"default|{advertise_key}"] == {}
    for redistribute_key in DEFAULT_VRF_ROUTE_REDISTRIBUTE:
        assert config["ROUTE_REDISTRIBUTE"][f"default|{redistribute_key}"] == {}
    assert DEFAULT_VRF_BGP_GLOBALS.items() <= config["BGP_GLOBALS"]["default"].items()
    json.dumps(config)


def test_default_vrf_policy_constants_are_read_only():
    """The policy constants must reject in-place edits.

    They are shared by every device generated in the process, so an accidental
    write anywhere in the codebase would silently change the policy for all of
    them instead of failing at the offending line.
    """
    with pytest.raises(TypeError):
        DEFAULT_VRF_VRF["enabled"] = "false"
    with pytest.raises(TypeError):
        DEFAULT_VRF_BGP_GLOBALS["holdtime"] = "9"
    with pytest.raises(TypeError):
        DEFAULT_VRF_BGP_GLOBALS_AF["l2vpn_evpn"] = {}
    with pytest.raises(TypeError):
        DEFAULT_VRF_BGP_GLOBALS_AF["l2vpn_evpn"]["advertise-all-vni"] = "false"


# ---------------------------------------------------------------------------
# generate_sonic_config — ownership model: BGP_GLOBALS["default"]
# ---------------------------------------------------------------------------


def test_generate_sonic_config_bgp_globals_default_extra_fields_dropped_on_regen(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Pre-existing BGP_GLOBALS['default'] fields must be dropped on regen.

    Per the ownership model, BGP_GLOBALS is a generated section: entries
    are unconditionally overwritten from NetBox data and hardcoded policy,
    so pre-existing fields from /etc/sonic/config_db.json must not survive.

    The orchestrator replaces BGP_GLOBALS['default'] wholesale rather than
    merging into a pre-existing entry, so the default VRF follows the same
    rule as every other generated section.
    """
    base = make_base_config()
    base["BGP_GLOBALS"]["default"] = {
        "router_id": "192.0.2.1",
        "local_asn": "4200000001",
        "custom_timer": "operator-value",  # not produced by the generator
    }
    base["BGP_GLOBALS_AF"]["default|ipv4_unicast"] = {"max_ebgp_paths": "64"}
    patch_base_config(mocker, base_config=base)
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU")

    assert "custom_timer" not in config["BGP_GLOBALS"]["default"]
    # The same holds for the address families: the generated policy wins over
    # whatever the base config carried for the default VRF.
    assert config["BGP_GLOBALS_AF"]["default|ipv4_unicast"]["max_ebgp_paths"] == "2"


def test_generate_sonic_config_stale_owned_entries_dropped_on_regen(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Owned-table entries removed from NetBox must not survive regen.

    The section helpers are mocked here, so nothing repopulates the owned
    tables: any entry present only because it was carried over from the base
    config_db.json must be gone after regen. The inherited tables
    (DEVICE_METADATA, VERSIONS) keep their base content.
    """
    base = make_base_config()
    # Stale entries an operator/earlier run left behind, now absent from NetBox.
    base["BGP_GLOBALS"]["old-vrf"] = {"router_id": "1.1.1.1"}
    base["VLAN_MEMBER"]["Vlan999|Ethernet0"] = {"tagging_mode": "tagged"}
    base["VXLAN_TUNNEL_MAP"]["vtepServ|map_999"] = {"vlan": "Vlan999", "vni": "999"}
    base["SNMP_SERVER_USER"] = {"olduser": {"shaKey": "x"}}
    base["SYSLOG_SERVER"] = {"10.9.9.9": {"severity": "info"}}
    # Inherited tables: must be preserved across regen.
    base["DEVICE_METADATA"]["localhost"] = {"type": "LeafRouter"}
    base["VERSIONS"] = {"DATABASE": {"VERSION": "version_4_5_0"}}
    patch_base_config(mocker, base_config=base)
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU", config_version=None)

    # Scaffolded owned tables are emptied; the orchestrator rewrites only the
    # default VRF in BGP_GLOBALS.
    assert config["BGP_GLOBALS"] == {
        "default": {
            **DEFAULT_VRF_BGP_GLOBALS,
            "router_id": "10.0.0.1",
            "local_asn": "4200000001",
        }
    }
    assert config["VLAN_MEMBER"] == {}
    assert config["VXLAN_TUNNEL_MAP"] == {}
    # On-demand owned tables are dropped entirely (no mocked helper recreates
    # them).
    assert "SNMP_SERVER_USER" not in config
    assert "SYSLOG_SERVER" not in config
    # Inherited tables survive untouched.
    assert config["DEVICE_METADATA"]["localhost"]["type"] == "LeafRouter"
    assert config["VERSIONS"]["DATABASE"]["VERSION"] == "version_4_5_0"


def test_generate_sonic_config_every_owned_table_drops_stale_entries(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Exhaustive counterpart to the sampled stale-drop test above.

    The sampled test reads well but only seeds a handful of tables. Here we
    seed a sentinel entry into *every* OWNED_TABLE_KEYS table and assert none
    of those sentinels survive regen, so the guarantee covers the whole owned
    set and stays in sync with it, including future additions.

    We assert on the sentinel key, not on the table being empty/absent: the
    orchestrator legitimately repopulates some owned tables itself (e.g.
    BGP_GLOBALS gets the default VRF), so "table is empty" is the wrong
    invariant. "The stale carry-over entry is gone" is the right one.
    """
    sentinel = "__stale_sentinel__"
    base = make_base_config()
    for owned_key in OWNED_TABLE_KEYS:
        # setdefault: on-demand owned tables are absent from the scaffold base.
        base.setdefault(owned_key, {})[sentinel] = {"stale": "value"}
    patch_base_config(mocker, base_config=base)
    device = make_orchestrator_device(primary_ip4=_ip("10.0.0.1/32"))

    config = generate_sonic_config(device, "HWSKU", config_version=None)

    survivors = [key for key in OWNED_TABLE_KEYS if sentinel in config.get(key, {})]
    assert survivors == [], f"stale entry survived in owned tables: {survivors}"


# ---------------------------------------------------------------------------
# generate_sonic_config — netbox_interfaces collection
# ---------------------------------------------------------------------------


def test_generate_sonic_config_handles_interfaces_without_optional_fields(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """``speed`` / ``type`` / ``tags`` are optional on NetBox interfaces — the
    orchestrator must tolerate any of them being missing or ``None`` and fall
    through to ``get_speed_from_port_type`` only when both are absent."""
    patch_base_config(mocker)
    iface_no_speed = SimpleNamespace(name="Ethernet0", speed=None, type=None, tags=[])
    iface_with_type = SimpleNamespace(
        name="Ethernet1",
        speed=None,
        type=SimpleNamespace(value="25gbase-x-sfp28"),
        tags=[],
    )
    patch_orchestrator_helpers.get_cached_device_interfaces.return_value = [
        iface_no_speed,
        iface_with_type,
    ]
    patch_orchestrator_helpers.get_speed_from_port_type.return_value = 25_000_000

    # Should not raise; the orchestrator builds netbox_interfaces internally
    # before delegating to _add_port_configurations (which is mocked).
    config = generate_sonic_config(make_orchestrator_device(), "HWSKU")

    assert isinstance(config, dict)
    patch_orchestrator_helpers._add_port_configurations.assert_called_once()


def test_generate_sonic_config_normalizes_interface_speeds_to_mbps(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """Explicit NetBox speeds are stored in kbps and must be converted to
    Mbps at collection time; speeds derived from the port type are already
    Mbps and pass through unchanged — ``netbox_interfaces`` carries a
    single unit for all downstream consumers."""
    patch_base_config(mocker)
    iface_explicit = SimpleNamespace(
        name="Ethernet0",
        speed=100_000_000,  # 100 G in kbps
        type=SimpleNamespace(value="100gbase-x-qsfp28"),
        tags=[],
    )
    iface_derived = SimpleNamespace(
        name="Ethernet1",
        speed=None,
        type=SimpleNamespace(value="100gbase-x-qsfp28"),
        tags=[],
    )
    patch_orchestrator_helpers.get_cached_device_interfaces.return_value = [
        iface_explicit,
        iface_derived,
    ]
    patch_orchestrator_helpers.get_speed_from_port_type.return_value = 100_000

    generate_sonic_config(make_orchestrator_device(), "HWSKU")

    args, _ = patch_orchestrator_helpers._add_port_configurations.call_args
    netbox_interfaces = args[5]
    assert netbox_interfaces["Ethernet0"]["speed"] == 100_000
    assert netbox_interfaces["Ethernet0"]["speed_explicit"] is True
    assert netbox_interfaces["Ethernet1"]["speed"] == 100_000
    assert netbox_interfaces["Ethernet1"]["speed_explicit"] is False


def test_generate_sonic_config_get_cached_interfaces_failure_logged(
    mocker, patch_orchestrator_helpers, make_orchestrator_device
):
    """If the per-device interface fetch fails, ``netbox_interfaces`` stays
    empty (warning logged) and the orchestrator continues — the section
    helpers will simply receive an empty mapping."""
    patch_base_config(mocker)
    patch_orchestrator_helpers.get_cached_device_interfaces.side_effect = RuntimeError(
        "netbox unreachable"
    )

    config = generate_sonic_config(make_orchestrator_device(), "HWSKU")

    assert isinstance(config, dict)
    # _add_port_configurations was still called with an (empty) dict.
    args, _ = patch_orchestrator_helpers._add_port_configurations.call_args
    # netbox_interfaces is the 6th positional argument: (config, port_config,
    # connected_interfaces, portchannel_info, breakout_info,
    # netbox_interfaces, vlan_info, device).
    assert args[5] == {}


# ---------------------------------------------------------------------------
# clear_*_cache helpers
# ---------------------------------------------------------------------------


def test_clear_metalbox_ip_cache_resets_to_empty_dict():
    config_generator._metalbox_ip_cache = {1: "10.0.0.1"}

    clear_metalbox_ip_cache()

    assert config_generator._metalbox_ip_cache == {}


def test_clear_metalbox_devices_cache_resets_to_none():
    config_generator._metalbox_devices_cache = {1: {"device": object()}}

    clear_metalbox_devices_cache()

    assert config_generator._metalbox_devices_cache is None


def test_clear_all_caches_clears_everything_and_port_config(mocker):
    """``clear_all_caches`` is the single entry point ``sync_sonic`` uses;
    if any of the resets is dropped we get cross-run contamination."""
    cpc = mocker.patch(
        "osism.tasks.conductor.sonic.config_generator.clear_port_config_cache"
    )
    config_generator._metalbox_ip_cache = {1: "10.0.0.1"}
    config_generator._metalbox_devices_cache = {1: {}}
    config_generator._get_conductor_bgp_max_paths()

    clear_all_caches()

    assert config_generator._metalbox_ip_cache == {}
    assert config_generator._metalbox_devices_cache is None
    assert config_generator._get_conductor_bgp_max_paths.cache_info().currsize == 0
    cpc.assert_called_once_with()
