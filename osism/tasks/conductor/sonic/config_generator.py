# SPDX-License-Identifier: Apache-2.0

"""Configuration generation logic for SONiC."""

import copy
import functools
import ipaddress
import json
import os
import re
from types import MappingProxyType
from typing import Optional
from loguru import logger

from osism import settings, utils
from osism.tasks.conductor.netbox import (
    get_device_interface_ips,
    get_device_loopbacks,
    get_device_oob_ip,
    get_device_vlans,
)
from osism.tasks.conductor.utils import (
    deep_decrypt,
    get_vault,
)
from .bgp import calculate_local_asn_from_ipv4
from .device import get_device_platform, get_device_hostname, get_device_mac_address
from .interface import (
    get_port_config,
    get_speed_from_port_type,
    convert_netbox_interface_to_sonic,
    convert_sonic_interface_to_alias,
    detect_breakout_ports,
    detect_port_channels,
    clear_port_config_cache,
)
from .connections import (
    get_connected_interfaces,
    get_connected_device_for_sonic_interface,
    get_connected_interface_ipv4_address,
    get_connected_interface_ip_addresses,
    is_numbered_neighbor_address,
)
from .cache import get_cached_device_interfaces
from .constants import (
    BGP_AF_IPV4_UNICAST,
    BGP_AF_IPV6_UNICAST,
    BGP_AF_L2VPN_EVPN_TAG,
    DEFAULT_SONIC_ROLES,
)

# Global cache for metalbox IPs per device to avoid duplicate lookups
_metalbox_ip_cache: dict[int, Optional[str]] = {}

# Global cache for all metalbox devices with their interfaces and IPs
_metalbox_devices_cache: Optional[dict] = None

# VXLAN VTEP name used for VXLAN tunnel configuration
VXLAN_VTEP_NAME = "vtepServ"

# Default listen port of the SONiC telemetry/gNMI container, used for the
# GNMI_ONLY control-plane ACL rule when TELEMETRY|gnmi does not set a port.
DEFAULT_GNMI_PORT = "8080"

# Config context key naming the next hop of the mgmt VRF default route. Read
# from the device's rendered config context.
MGMT_GATEWAY_CONTEXT_KEY = "_segment_mgmt_gateway_ipv4"

# Top-level scaffold keys that the orchestrator and downstream helpers index
# into directly. Kept as a single source of truth so that the production code
# and the test helpers cannot drift apart when keys are added or removed.
TOP_LEVEL_SCAFFOLD_KEYS = (
    "DEVICE_METADATA",
    "BGP_GLOBALS",
    "BGP_GLOBALS_AF",
    "BGP_GLOBALS_AF_NETWORK",
    "BGP_GLOBALS_ROUTE_ADVERTISE",
    "BGP_NEIGHBOR",
    "BGP_NEIGHBOR_AF",
    "MGMT_INTERFACE",
    "STATIC_ROUTE",
    "BREAKOUT_CFG",
    "BREAKOUT_PORTS",
    "NTP_SERVER",
    "DNS_NAMESERVER",
    "PORT",
    "INTERFACE",
    "VLAN",
    "VLAN_INTERFACE",
    "VLAN_MEMBER",
    "LOOPBACK",
    "LOOPBACK_INTERFACE",
    "PORTCHANNEL",
    "PORTCHANNEL_INTERFACE",
    "PORTCHANNEL_MEMBER",
    "VRF",
    "VXLAN_TUNNEL",
    "VXLAN_EVPN_NVO",
    "VXLAN_TUNNEL_MAP",
    "VERSIONS",
)

# Tables inherited from the base config_db.json: not dropped on regen, so their
# base content is preserved, while the generator updates only selected fields in
# place (DEVICE_METADATA localhost attributes, VERSIONS.DATABASE.VERSION) rather
# than rebuilding them wholesale (see the ownership model on
# generate_sonic_config).
INHERITED_TABLE_KEYS = ("DEVICE_METADATA", "VERSIONS")

# Tables read from the base config_db.json but never modified by the generator:
# their values are consumed (via a defensive config.get(...), so a missing table
# is tolerated). They are neither dropped nor written, so such a table passes
# through to the output unchanged -- the same output behaviour as a pass-through
# table, the difference being only that the generator depends on this one as an
# input. Distinct from inherited tables, which the generator also writes selected
# fields into; the distinction is read-only vs. read-and-update, not the access
# syntax (inherited tables are read via config.get() too). For example, the gNMI
# listen port is read from TELEMETRY. Must stay disjoint from OWNED_TABLE_KEYS --
# a read-only table dropped up front would always read back empty.
READ_ONLY_TABLE_KEYS = ("TELEMETRY",)

# Owned tables that are also scaffolded: every scaffold key except the
# inherited ones. The orchestrator setdefault-creates these up front, so
# downstream helpers can index into them unconditionally.
SCAFFOLDED_OWNED_TABLE_KEYS = tuple(
    key for key in TOP_LEVEL_SCAFFOLD_KEYS if key not in INHERITED_TABLE_KEYS
)

# Owned tables that are not scaffolded: helpers create and assign them
# directly rather than through the scaffold setdefault. Most are written only
# when NetBox carries the corresponding data, so when that data is absent the
# table is simply left out of the generated config. The exception is
# SNMP_SERVER, which _add_snmp_configuration always emits with hardcoded
# defaults (location "Data Center", contact "info@example.com") even when the
# device has no SNMP data in NetBox.
ON_DEMAND_OWNED_TABLE_KEYS = (
    "ACL_RULE",
    "ACL_TABLE",
    "ROUTE_REDISTRIBUTE",
    "SNMP_SERVER",
    "SNMP_AGENT_ADDRESS_CONFIG",
    "SNMP_SERVER_GROUP_MEMBER",
    "SNMP_SERVER_USER",
    "SNMP_SERVER_PARAMS",
    "SNMP_SERVER_TARGET",
    "SYSLOG_SERVER",
)

# Tables fully owned by the generator and rebuilt from scratch on every regen.
# Their base content is dropped up front so entries removed from NetBox (e.g.
# a deleted VLAN_MEMBER, VRF, VXLAN_TUNNEL_MAP, or SNMP user) cannot survive as
# stale config.
OWNED_TABLE_KEYS = SCAFFOLDED_OWNED_TABLE_KEYS + ON_DEMAND_OWNED_TABLE_KEYS

# Owned tables written by more than one section helper. Single-owner tables may
# be reassigned wholesale (config["X"] = {...}); these may not -- each helper
# must merge only its own named entries (config.setdefault("X", {}) then
# config["X"]["MY_KEY"] = ...), or whichever helper runs second drops the
# first's entries. ACL_TABLE/ACL_RULE are co-owned by the control-plane ACL
# helpers (SSH, SNMP, gNMI). They are listed here ahead of those helpers so the
# per-key pattern is enforced from the first one that lands; they join
# ON_DEMAND_OWNED_TABLE_KEYS in the same change (so the central drop clears them
# before any helper merges). The VRF, BGP_GLOBALS* and ROUTE_REDISTRIBUTE
# tables are co-owned by _add_default_vrf_configuration (default-VRF entries,
# see DEFAULT_VRF_* below) and _add_vrf_configuration (per-VRF entries). The
# per-key rule is enforced by
# test_config_generator_ownership.py::TestMultiOwnerTableGuard.
MULTI_OWNER_OWNED_TABLE_KEYS = (
    "ACL_TABLE",
    "ACL_RULE",
    "VRF",
    "BGP_GLOBALS",
    "BGP_GLOBALS_AF",
    "BGP_GLOBALS_ROUTE_ADVERTISE",
    "ROUTE_REDISTRIBUTE",
)

# Configuration of the default VRF, emitted by _add_default_vrf_configuration
# on every regen.
#
# These entries used to ship in the base config_db.json (files/sonic/config_db.json,
# installed into the conductor image at /etc/sonic/config_db.json), with the
# generator adding only the VRF-specific ones. The tables holding them are owned,
# so their base content is dropped up front -- which silently removed the
# default-VRF entries on every regen and, with them, the default VRF's EVPN route
# advertisement (#2515). The generator therefore owns these entries too; the
# values are the ones the base config used to carry. Policy constants are where
# such defaults belong -- see "Where defaults belong" in the ownership model on
# generate_sonic_config.
#
# The mappings are read-only views: they are module-level state shared by every
# device, so an in-place edit would rewrite the policy for the whole process.
# Callers copy them into the config with dict(), which both detaches the entry
# and unwraps the proxy -- a mappingproxy in the config would not survive JSON
# serialization. A shallow copy suffices because the values are strings.
DEFAULT_VRF_VRF = MappingProxyType({"enabled": "true"})

DEFAULT_VRF_BGP_GLOBALS = MappingProxyType(
    {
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
    }
)

# Address families of the default VRF, keyed by the afi-safi part of the
# BGP_GLOBALS_AF key ("default|<afi-safi>").
DEFAULT_VRF_BGP_GLOBALS_AF = MappingProxyType(
    {
        "ipv4_unicast": MappingProxyType(
            {
                "ibgp_equal_cluster_length": "false",
                "route_flap_dampen": "false",
            }
        ),
        "ipv6_unicast": MappingProxyType(
            {
                "ibgp_equal_cluster_length": "false",
            }
        ),
        "l2vpn_evpn": MappingProxyType(
            {
                "advertise-all-vni": "true",
                "advertise-svi-ip": "true",
                "dad-enabled": "true",
            }
        ),
    }
)

# Multipath limits of the default VRF. Resolved per device by
# _get_bgp_max_paths; the range is the one sonic-bgp-global.yang gives both
# fields.
BGP_MAX_PATHS_FIELDS = ("max_ebgp_paths", "max_ibgp_paths")
DEFAULT_BGP_MAX_PATHS = 2
BGP_MAX_PATHS_MIN = 1
BGP_MAX_PATHS_MAX = 256
# A limit given as a string. Only the captured digits are converted, so the
# length of the input never reaches int(): the conversion raises ValueError
# beyond 4300 digits, and leading zeros count towards that limit.
BGP_MAX_PATHS_PATTERN = re.compile(r"0*([0-9]{1,3})")

# Address families of the default VRF that take the multipath limits.
DEFAULT_VRF_MULTIPATH_AFS = ("ipv4_unicast", "ipv6_unicast")

# Route advertisements of the default VRF, keyed by the part of the
# BGP_GLOBALS_ROUTE_ADVERTISE key that follows "default|". Advertising the
# IPv4/IPv6 unicast routes of the default VRF into L2VPN EVPN is what makes
# subnets attached to one leaf reachable from another.
DEFAULT_VRF_BGP_GLOBALS_ROUTE_ADVERTISE = (
    "L2VPN_EVPN|IPV4_UNICAST",
    "L2VPN_EVPN|IPV6_UNICAST",
)

# Route redistribution of the default VRF, keyed by the part of the
# ROUTE_REDISTRIBUTE key that follows "default|". Without these, the routes of
# the networks directly attached to the switch are no longer redistributed into
# BGP for the default VRF.
DEFAULT_VRF_ROUTE_REDISTRIBUTE = (
    "connected|bgp|ipv4",
    "connected|bgp|ipv6",
)


def natural_sort_key(port_name):
    """Extract numeric part from port name for natural sorting."""
    match = re.search(r"(\d+)", port_name)
    return int(match.group(1)) if match else 0


def generate_sonic_config(device, hwsku, device_as_mapping=None, config_version=None):
    """Generate minimal SONiC config.json for a device.

    Args:
        device: NetBox device object
        hwsku: Hardware SKU name
        device_as_mapping: Dict mapping device IDs to pre-calculated AS numbers for spine/superspine groups
        config_version: Optional custom CONFIG DB VERSION (e.g., "version_4_0_1")

    Returns:
        dict: Minimal SONiC configuration dictionary

    Config ownership model:
        The generator builds on a base config_db.json and classifies every
        table it touches into one of four categories.

        What the base config is: this repo's files/sonic/config_db.json, which
        the Containerfile installs into the conductor image at
        /etc/sonic/config_db.json. The generator reads that path from its own
        container filesystem. It is *not* the switch's SONiC image config and
        not a per-device file — nothing from a device's own config_db.json ever
        reaches the generator. Everything device-specific comes from NetBox and
        the policy in this module; the base config supplies the shared content
        of the inherited, read-only and pass-through tables below, which
        nothing else provides. Because the base config is baked into a
        container image, it is not an operator-editable surface either:
        customizations must be modeled in NetBox or expressed as generator
        policy, never applied directly to the file.

        - Owned (OWNED_TABLE_KEYS): fully owned by the generator and rebuilt
          from scratch every regen from NetBox data and hardcoded SONiC
          policy. Their base content is dropped up front, so neither
          pre-existing values nor entries removed from NetBox survive.
        - Inherited (INHERITED_TABLE_KEYS): not dropped on regen, so the base
          content is preserved, while the generator updates selected fields in
          place — currently DEVICE_METADATA localhost attributes (hostname,
          hwsku, platform, mac) and the VERSIONS.DATABASE.VERSION.
          Scaffold-created when absent, so they always exist at access time
          even on a fresh base config.
        - Read-only (READ_ONLY_TABLE_KEYS): read from the base config but
          never modified by the generator. The defining property is
          behavioural, not the access syntax: inherited tables are also read
          via config.get(), so .get() alone does not distinguish the two.
          READ_ONLY_TABLE_KEYS lists the current members.
        - Pass-through: every table the generator never references. Left
          untouched and unmanaged; not a supported place for operator
          customizations either.

        Where defaults belong: owned tables are dropped before any helper
        runs, so a populated *owned* table in files/sonic/config_db.json is
        dead content — silently discarded on every regen. Defaults the
        generator needs must live in this module as policy constants (see the
        DEFAULT_VRF_* mappings), never in the base config. #2515 was exactly
        this mistake: the default-VRF BGP entries shipped in the base config,
        the ownership drop removed them, and nothing regenerated them, so the
        default VRF stopped advertising its routes into EVPN. Only inherited,
        read-only and pass-through tables carry meaningful base content.
        The rule is about owned tables specifically: a read-only table such
        as TELEMETRY is a dependency that legitimately lives only in the base
        config, because the generator reads it rather than emitting it.

        The base config ships *only* in the container image — files/ is not
        Python package data — so a generator running outside that image (pip
        install, test harness) finds nothing and falls back to the hardcoded
        defaults. Point SONIC_BASE_CONFIG_PATH at the in-repo copy there.

        A static guard test (see test_config_generator_ownership.py) parses
        this module and fails the build if it references a table that is not
        owned, inherited, or read-only — so a newly handled table cannot
        silently fall into the unpoliced pass-through tier and reintroduce
        stale config.

        The four categories above are *table-level ownership*, which applies to
        config_db.json: the generator owns whole tables and may drop-and-rebuild
        them because the file has no external co-owner. SONiC config is also
        written to the NetBox device local_context_data, a store co-owned with
        other generators (frr_parameters, netplan_parameters). That store uses a
        different regime — *partitioned key ownership*: own only the
        sonic_config key — carry the existing context forward and overwrite
        just that key, never writing back a context that drops the co-owners'
        keys (see save_config_to_netbox in exporter.py). The deciding factor is
        the external co-owner.
    """
    # Get port configuration for the HWSKU
    port_config = get_port_config(hwsku)

    # Get port channel configuration from NetBox first (needed by get_connected_interfaces)
    portchannel_info = detect_port_channels(device)

    # Get connected interfaces to determine admin_status
    connected_interfaces, connected_portchannels = get_connected_interfaces(
        device, portchannel_info
    )

    # Get OOB IP for management interface
    oob_ip_result = get_device_oob_ip(device)

    # Get VLAN configuration from NetBox
    vlan_info = get_device_vlans(device)

    # Get Loopback configuration from NetBox
    loopback_info = get_device_loopbacks(device)

    # Get VRF configuration from NetBox
    vrf_info = _get_vrf_info(device)

    # Get interface IP addresses from NetBox
    interface_ips = get_device_interface_ips(device)

    # Get IPv4 addresses from transfer role prefixes
    transfer_ips = _get_transfer_role_ipv4_addresses(device)

    # Get breakout port configuration from NetBox
    breakout_info = detect_breakout_ports(device)

    # Get all interfaces from NetBox with their speeds and types
    netbox_interfaces = {}
    try:
        interfaces = get_cached_device_interfaces(device.id)
        for interface in interfaces:
            # Convert NetBox interface name to SONiC format for lookup
            interface_speed = getattr(interface, "speed", None)
            # Track if speed was explicitly set in NetBox (not derived from port type)
            speed_explicit = bool(interface_speed)
            if speed_explicit:
                # NetBox stores explicit interface speeds in kbps, normalize
                # to Mbps so "speed" always carries a single unit
                interface_speed = int(interface_speed) // 1000
            elif hasattr(interface, "type") and interface.type:
                # Speeds derived from the port type are already in Mbps
                interface_speed = get_speed_from_port_type(interface.type.value)
            sonic_name = convert_netbox_interface_to_sonic(interface, device)
            netbox_interfaces[sonic_name] = {
                "speed": interface_speed,
                "speed_explicit": speed_explicit,
                "tags": getattr(interface, "tags"),
                "type": (
                    getattr(interface.type, "value", None)
                    if hasattr(interface, "type") and interface.type
                    else None
                ),
                "netbox_name": interface.name,
            }
    except Exception as e:
        logger.warning(f"Could not get interface details from NetBox: {e}")

    # Get device metadata using helper functions
    platform = get_device_platform(device, hwsku)
    hostname = get_device_hostname(device)
    mac_address = get_device_mac_address(device)

    # Try to load the base configuration (see the ownership model above)
    # Always start with a fresh, empty configuration for each device
    base_config_path = settings.SONIC_BASE_CONFIG_PATH
    config = {}

    try:
        if os.path.exists(base_config_path):
            with open(base_config_path, "r") as f:
                base_config = json.load(f)
                # Create a deep copy to ensure no cross-device contamination
                config = copy.deepcopy(base_config)
                logger.info(
                    f"Loaded fresh base configuration from {base_config_path} for device {device.name}"
                )
        else:
            # Warn rather than debug: the base config supplies content nothing
            # else does, so the result is incomplete in ways that are easy to
            # miss. Absent are the DEVICE_METADATA localhost fields the
            # generator does not itself write (type, default_config_profile,
            # frr_mgmt_framework_config, intf_naming_mode) and every
            # pass-through table (FEATURE, CLASSIFIER_TABLE, the POLICY_* set,
            # ...); the read-only TELEMETRY gNMI port falls back to
            # DEFAULT_GNMI_PORT. What the generator writes itself is unaffected
            # -- the localhost attributes it owns (hostname, hwsku, platform,
            # mac) and the DATABASE VERSION default -- which is precisely why
            # the gap is easy to overlook downstream. Set
            # SONIC_BASE_CONFIG_PATH when running outside the conductor image.
            logger.warning(
                f"Base config file {base_config_path} not found, starting with empty config for device {device.name}"
            )
    except Exception as e:
        logger.warning(
            f"Could not load base configuration from {base_config_path} for device {device.name}: {e}"
        )
        # Ensure we start fresh even on error
        config = {}

    # Drop any owned-table content carried over from the on-disk base config.
    # These tables are fully regenerated below from NetBox data and SONiC
    # policy, so entries removed from NetBox must not survive as stale config.
    # The inherited tables (DEVICE_METADATA, VERSIONS) keep their base content.
    for _owned_key in OWNED_TABLE_KEYS:
        config.pop(_owned_key, None)

    # Ensure the top-level scaffold keys the orchestrator and downstream
    # helpers index into directly are always present, even when the on-disk
    # base config is missing or only partially populated.
    for _scaffold_key in TOP_LEVEL_SCAFFOLD_KEYS:
        config.setdefault(_scaffold_key, {})

    # Update DEVICE_METADATA with NetBox information
    if "localhost" not in config["DEVICE_METADATA"]:
        config["DEVICE_METADATA"]["localhost"] = {}

    config["DEVICE_METADATA"]["localhost"].update(
        {
            "hostname": hostname,
            "hwsku": hwsku,
            "platform": platform,
            "mac": mac_address,
        }
    )

    # Add the configuration of the default VRF
    _add_default_vrf_configuration(config, device, device_as_mapping)

    # Add port configurations
    _add_port_configurations(
        config,
        port_config,
        connected_interfaces,
        portchannel_info,
        breakout_info,
        netbox_interfaces,
        vlan_info,
        device,
    )

    # Add interface configurations
    _add_interface_configurations(
        config,
        connected_interfaces,
        portchannel_info,
        interface_ips,
        netbox_interfaces,
        device,
    )

    # Add BGP configurations
    _add_bgp_configurations(
        config,
        connected_interfaces,
        connected_portchannels,
        portchannel_info,
        device,
        device_as_mapping,
        interface_ips,
        netbox_interfaces,
        transfer_ips,
        utils.nb,
        vlan_info,
        vrf_info,
    )

    # Add NTP server configuration (device-specific)
    _add_ntp_configuration(config, device)

    # Add DNS server configuration (device-specific)
    _add_dns_configuration(config, device)

    # Add VLAN configuration
    _add_vlan_configuration(config, vlan_info, netbox_interfaces, device)

    # Add Loopback configuration
    _add_loopback_configuration(config, loopback_info)

    # Add log-server configuration
    _add_log_server_configuration(config, device)

    # Add management interface configuration
    if oob_ip_result:
        oob_ip, prefix_len = oob_ip_result
        config["MGMT_INTERFACE"]["eth0"] = {"admin_status": "up"}
        config["MGMT_INTERFACE"][f"eth0|{oob_ip}/{prefix_len}"] = {}
        gateway = _get_mgmt_gateway_override(device, oob_ip, prefix_len)
        if gateway is None:
            gateway = _get_metalbox_ip_for_device(device)
        config["STATIC_ROUTE"]["mgmt|0.0.0.0/0"] = {"nexthop": gateway}
        # Restrict control-plane services (SSH, SNMP, gNMI) to the OOB network
        _add_ctrlplane_acls(config, oob_ip, prefix_len)
    else:
        oob_ip = None

    # Add SNMP configuration
    _add_snmp_configuration(config, device, oob_ip)

    # Add breakout configuration
    if breakout_info["breakout_cfgs"]:
        config["BREAKOUT_CFG"].update(breakout_info["breakout_cfgs"])
    if breakout_info["breakout_ports"]:
        # Project each entry to the SONiC schema ({port: {"master": <port>}});
        # the full stash (declared/lanes/speed) stays in breakout_info for the
        # PORT-building helpers and must not leak into the owned table.
        for child, entry in breakout_info["breakout_ports"].items():
            config["BREAKOUT_PORTS"][child] = {"master": entry["master"]}

    # Add port channel configuration
    _add_portchannel_configuration(config, portchannel_info)

    # Add VRF configuration
    _add_vrf_configuration(config, vrf_info, netbox_interfaces)

    # Set DATABASE VERSION from config_version parameter or default.
    # VERSIONS itself is guaranteed by the TOP_LEVEL_SCAFFOLD_KEYS setdefault
    # loop above; only the nested DATABASE entry still needs guarding.
    if "DATABASE" not in config["VERSIONS"]:
        config["VERSIONS"]["DATABASE"] = {}

    if config_version:
        # Normalize config_version: add "version_" prefix if not present
        normalized_version = config_version
        if not config_version.startswith("version_"):
            normalized_version = f"version_{config_version}"
            logger.debug(
                f"Normalized config_version from '{config_version}' to '{normalized_version}' for device {device.name}"
            )

        config["VERSIONS"]["DATABASE"]["VERSION"] = normalized_version
        logger.info(
            f"Using custom config_version '{normalized_version}' for device {device.name}"
        )
    elif "VERSION" not in config.get("VERSIONS", {}).get("DATABASE", {}):
        config["VERSIONS"]["DATABASE"]["VERSION"] = "version_4_0_1"
        logger.debug(
            f"Using default config_version 'version_4_0_1' for device {device.name}"
        )

    return config


def _add_port_configurations(
    config,
    port_config,
    connected_interfaces,
    portchannel_info,
    breakout_info,
    netbox_interfaces,
    vlan_info,
    device,
):
    """Add port configurations to config."""
    # Sort ports naturally (Ethernet0, Ethernet4, Ethernet8, ...)
    sorted_ports = sorted(port_config.keys(), key=natural_sort_key)

    for port_name in sorted_ports:
        port_info = port_config[port_name]

        # Skip master ports that have breakout configurations
        # These will be replaced by their individual breakout ports
        if port_name in breakout_info["breakout_cfgs"]:
            logger.debug(
                f"Skipping master port {port_name} - has breakout configuration"
            )
            continue

        # Set admin_status to "up" if port is connected or is a port channel member, otherwise "down"
        admin_status = (
            "up"
            if (
                port_name in connected_interfaces
                or port_name in portchannel_info["member_mapping"]
            )
            else "down"
        )

        # Check if this port is a breakout port and adjust speed and lanes accordingly
        port_speed = port_info["speed"]
        port_lanes = port_info["lanes"]

        # Override with NetBox data if available
        # - Always use explicitly set NetBox speed (overrides port config)
        # - Use derived speed (from port type) only if port config has no speed
        # Note: netbox_interfaces speeds are already normalized to Mbps
        if port_name in netbox_interfaces:
            netbox_speed = netbox_interfaces[port_name]["speed"]
            speed_explicit = netbox_interfaces[port_name].get("speed_explicit", False)
            if netbox_speed:
                sonic_speed = str(int(netbox_speed))
                if speed_explicit:
                    # Explicitly set speed in NetBox always takes precedence
                    if sonic_speed != str(port_speed):
                        logger.info(
                            f"Using explicit NetBox speed {sonic_speed} Mbps for port {port_name} "
                            f"(overriding port config speed: {port_speed})"
                        )
                    port_speed = sonic_speed
                elif not port_speed or port_speed == "0":
                    # Derived speed (from port type) only used if port config has no speed
                    logger.info(
                        f"Using derived NetBox speed {sonic_speed} Mbps for port {port_name} "
                        f"(hardware config had: {port_speed})"
                    )
                    port_speed = sonic_speed

        if port_name in breakout_info["breakout_ports"]:
            bp = breakout_info["breakout_ports"][port_name]
            # Get the master port to determine original speed and lanes
            master_port = bp["master"]

            if bp.get("declared"):
                # Declared-mode stash is authoritative: it takes precedence over
                # the NetBox-speed override and the inferred lane calculation.
                port_speed = str(bp["speed"])
                port_lanes = bp["lanes"]
            else:
                # Override with individual breakout port speed from NetBox if available
                if (
                    port_name in netbox_interfaces
                    and netbox_interfaces[port_name]["speed"]
                ):
                    port_speed = str(int(netbox_interfaces[port_name]["speed"]))
                    logger.debug(
                        f"Using NetBox speed {port_speed} Mbps for breakout port {port_name}"
                    )
                elif master_port in breakout_info["breakout_cfgs"]:
                    # Fallback to extracting speed from breakout mode
                    brkout_mode = breakout_info["breakout_cfgs"][master_port][
                        "brkout_mode"
                    ]
                    if "10G" in brkout_mode:
                        port_speed = "10000"
                    elif "25G" in brkout_mode:
                        port_speed = "25000"
                    elif "50G" in brkout_mode:
                        port_speed = "50000"
                    elif "100G" in brkout_mode:
                        port_speed = "100000"
                    elif "200G" in brkout_mode:
                        port_speed = "200000"

                # Calculate individual lane for this breakout port
                port_lanes = _calculate_breakout_port_lane(
                    port_name, master_port, port_config
                )

        # Generate correct alias based on port name and speed
        interface_speed = int(port_speed) if port_speed else None
        is_breakout_port = port_name in breakout_info["breakout_ports"]
        correct_alias = convert_sonic_interface_to_alias(
            port_name, interface_speed, is_breakout_port, port_config
        )

        # Use master port index for breakout ports
        port_index = port_info["index"]
        if is_breakout_port:
            master_port = breakout_info["breakout_ports"][port_name]["master"]
            if master_port in port_config:
                port_index = port_config[master_port]["index"]

        port_data = {
            "admin_status": admin_status,
            "alias": correct_alias,
            "index": port_index,
            "lanes": port_lanes,
            "speed": port_speed,
            "mtu": "9100",
            "adv_speeds": "all",
            "autoneg": "off",
            "link_training": "off",
            "unreliable_los": "auto",
        }

        # Add valid_speeds if available in port_info, otherwise use port speed
        if "valid_speeds" in port_info:
            port_data["valid_speeds"] = port_info["valid_speeds"]
        elif port_speed:
            # Use port speed as valid_speeds if not configured in port_info
            port_data["valid_speeds"] = port_speed

        # Override valid_speeds for breakout ports based on their individual speed
        if port_name in breakout_info["breakout_ports"]:
            # For breakout ports, set valid_speeds based on the port's speed
            breakout_valid_speeds = _get_breakout_port_valid_speeds(port_speed)
            if breakout_valid_speeds:
                port_data["valid_speeds"] = breakout_valid_speeds

        config["PORT"][port_name] = port_data

    # Add all breakout ports (since master ports were skipped above)
    _add_missing_breakout_ports(
        config,
        breakout_info,
        port_config,
        connected_interfaces,
        portchannel_info,
        netbox_interfaces,
    )

    # Add tagged VLANs to PORT configuration
    _add_tagged_vlans_to_ports(config, vlan_info, netbox_interfaces, device)


def _get_breakout_port_valid_speeds(port_speed):
    """Get valid speeds for a breakout port based on its configured speed."""
    if not port_speed:
        return None

    speed_int = int(port_speed)

    if speed_int == 10000:
        return "10000,1000"
    elif speed_int == 25000:
        return "25000,10000,1000"
    elif speed_int == 50000:
        return "50000,25000,10000,1000"
    elif speed_int == 100000:
        return "100000,50000,25000,10000,1000"
    elif speed_int == 200000:
        return "200000,100000,50000,25000,10000,1000"
    else:
        # For other speeds, include common lower speeds
        return f"{port_speed},10000,1000"


def _calculate_breakout_port_lane(port_name, master_port, port_config):
    """Calculate lane(s) for a breakout port.

    Supports both standard breakout (4 lanes -> 4x1 lane ports) and
    400G breakout (8 lanes -> 4x2 lane ports).

    Examples:
        Standard 100G -> 4x25G (4 lanes total):
            Master: Ethernet0 with lanes "1,2,3,4"
            Ethernet0 -> "1"
            Ethernet1 -> "2"
            Ethernet2 -> "3"
            Ethernet3 -> "4"

        400G -> 4x100G (8 lanes total):
            Master: Ethernet0 with lanes "73,74,75,76,77,78,79,80"
            Ethernet0 -> "73,74"
            Ethernet2 -> "75,76"
            Ethernet4 -> "77,78"
            Ethernet6 -> "79,80"
    """
    # Get master port's lanes from port_config
    if master_port in port_config:
        master_lanes = port_config[master_port]["lanes"]
        # Parse lane range (e.g., "1,2,3,4" or "1-4")
        if "," in master_lanes:
            lanes_list = [int(lane.strip()) for lane in master_lanes.split(",")]
        elif "-" in master_lanes:
            start, end = map(int, master_lanes.split("-"))
            lanes_list = list(range(start, end + 1))
        else:
            # Single lane or simple number
            lanes_list = [int(master_lanes)]

        total_lanes = len(lanes_list)

        # Determine lanes per port based on total lanes
        if total_lanes == 8:
            # 400G breakout: 8 lanes -> 4 ports with 2 lanes each
            lanes_per_port = 2
            logger.debug(
                f"Detected 400G breakout for {master_port}: 8 lanes -> 4x2 lanes per port"
            )
        elif total_lanes == 4:
            # Standard breakout: 4 lanes -> 4 ports with 1 lane each
            lanes_per_port = 1
        else:
            # Unexpected lane count, log warning and use default
            logger.warning(
                f"Unexpected lane count {total_lanes} for master port {master_port}, defaulting to 1 lane per port"
            )
            lanes_per_port = 1

        # Calculate which lane(s) this breakout port should use
        port_match = re.match(r"Ethernet(\d+)", port_name)
        if port_match:
            sonic_port_num = int(port_match.group(1))
            master_port_match = re.match(r"Ethernet(\d+)", master_port)
            if master_port_match:
                master_port_num = int(master_port_match.group(1))

                # Calculate port increment (considering the port naming pattern)
                port_increment = sonic_port_num - master_port_num

                # Calculate subport index based on lanes per port
                # For 400G: Ethernet0,2,4,6 -> indices 0,1,2,3
                # For standard: Ethernet0,1,2,3 -> indices 0,1,2,3
                subport_index = port_increment // lanes_per_port

                # Extract the appropriate lanes for this subport
                start_lane_idx = subport_index * lanes_per_port
                end_lane_idx = start_lane_idx + lanes_per_port

                if end_lane_idx <= len(lanes_list):
                    selected_lanes = lanes_list[start_lane_idx:end_lane_idx]
                    result = ",".join(str(lane) for lane in selected_lanes)
                    logger.debug(
                        f"Breakout lane calculation: {port_name} (offset={port_increment}, "
                        f"subport_index={subport_index}) -> lanes {result}"
                    )
                    return result
                else:
                    logger.warning(
                        f"Breakout port {port_name}: calculated lane range [{start_lane_idx}:{end_lane_idx}] "
                        f"out of bounds for lanes_list {lanes_list}"
                    )
    return "1"  # Default fallback


def _add_missing_breakout_ports(
    config,
    breakout_info,
    port_config,
    connected_interfaces,
    portchannel_info,
    netbox_interfaces,
):
    """Add all breakout ports to config (master ports are skipped in main loop)."""
    for port_name in breakout_info["breakout_ports"]:
        if port_name not in config["PORT"]:
            # Get the master port to determine configuration
            bp = breakout_info["breakout_ports"][port_name]
            master_port = bp["master"]

            if bp.get("declared"):
                port_speed = str(bp["speed"])
                port_lanes = bp["lanes"]
            else:
                # Override with individual breakout port speed from NetBox if available
                # Note: netbox_interfaces speeds are already normalized to Mbps
                if (
                    port_name in netbox_interfaces
                    and netbox_interfaces[port_name]["speed"]
                ):
                    port_speed = str(int(netbox_interfaces[port_name]["speed"]))
                    logger.debug(
                        f"Using NetBox speed {port_speed} Mbps for missing breakout port {port_name}"
                    )
                elif master_port in breakout_info["breakout_cfgs"]:
                    # Fallback to extracting speed from breakout mode
                    brkout_mode = breakout_info["breakout_cfgs"][master_port][
                        "brkout_mode"
                    ]
                    if "10G" in brkout_mode:
                        port_speed = "10000"
                    elif "25G" in brkout_mode:
                        port_speed = "25000"
                    elif "50G" in brkout_mode:
                        port_speed = "50000"
                    elif "100G" in brkout_mode:
                        port_speed = "100000"
                    elif "200G" in brkout_mode:
                        port_speed = "200000"
                    else:
                        port_speed = "25000"  # Default fallback
                else:
                    port_speed = "25000"  # Default fallback

                # Calculate individual lane for this breakout port
                port_lanes = _calculate_breakout_port_lane(
                    port_name, master_port, port_config
                )

            # Set admin_status based on connection or port channel membership
            admin_status = (
                "up"
                if (
                    port_name in connected_interfaces
                    or port_name in portchannel_info["member_mapping"]
                )
                else "down"
            )

            # Generate correct alias (breakout port always gets subport notation)
            interface_speed = int(port_speed)
            correct_alias = convert_sonic_interface_to_alias(
                port_name, interface_speed, is_breakout=True, port_config=port_config
            )

            # Use master port index for breakout ports
            port_index = "1"  # Default fallback
            if master_port in port_config:
                port_index = port_config[master_port]["index"]

            port_data = {
                "admin_status": admin_status,
                "alias": correct_alias,
                "index": port_index,
                "lanes": port_lanes,
                "speed": port_speed,
                "mtu": "9100",
                "adv_speeds": "all",
                "autoneg": "off",
                "link_training": "off",
                "unreliable_los": "auto",
            }

            # For breakout ports, check if master port has valid_speeds
            if (
                master_port in port_config
                and "valid_speeds" in port_config[master_port]
            ):
                port_data["valid_speeds"] = port_config[master_port]["valid_speeds"]

            # Override valid_speeds for breakout ports based on their individual speed
            breakout_valid_speeds = _get_breakout_port_valid_speeds(port_speed)
            if breakout_valid_speeds:
                port_data["valid_speeds"] = breakout_valid_speeds

            config["PORT"][port_name] = port_data


def _add_tagged_vlans_to_ports(config, vlan_info, netbox_interfaces, device):
    """Add tagged VLANs to PORT configuration."""
    # Build reverse mapping once: NetBox interface name -> SONiC interface name (O(1) lookups)
    netbox_name_to_sonic = {
        info["netbox_name"]: sonic_name
        for sonic_name, info in netbox_interfaces.items()
    }

    # Build a mapping of ports to their tagged VLANs
    port_tagged_vlans = {}
    for vid, members in vlan_info["vlan_members"].items():
        for netbox_interface_name, tagging_mode in members.items():
            # Convert NetBox interface name to SONiC format using O(1) lookup
            sonic_interface_name = netbox_name_to_sonic.get(netbox_interface_name)
            if not sonic_interface_name:
                logger.warning(
                    f"Interface {netbox_interface_name} not found in mapping"
                )
                continue

            # Only add if this is a tagged VLAN (not untagged)
            if tagging_mode == "tagged":
                if sonic_interface_name not in port_tagged_vlans:
                    port_tagged_vlans[sonic_interface_name] = []
                port_tagged_vlans[sonic_interface_name].append(str(vid))

    # Update PORT configuration with tagged VLANs
    for port_name in config["PORT"]:
        if port_name in port_tagged_vlans:
            # Sort the VLAN IDs numerically for consistent ordering
            tagged_vlans = sorted(port_tagged_vlans[port_name], key=int)
            config["PORT"][port_name]["tagged_vlans"] = tagged_vlans


def _add_interface_configurations(
    config,
    connected_interfaces,
    portchannel_info,
    interface_ips,
    netbox_interfaces,
    device,
):
    """Add INTERFACE configuration for connected interfaces."""
    for port_name in config["PORT"]:
        # Check if this port is in the connected interfaces set and not a port channel member
        if (
            port_name in connected_interfaces
            and port_name not in portchannel_info["member_mapping"]
        ):
            # Find the NetBox interface name for this SONiC port
            netbox_interface_name = None
            if port_name in netbox_interfaces:
                netbox_interface_name = netbox_interfaces[port_name]["netbox_name"]

            # Check if this interface has an IPv4 address assigned
            ipv4_address = None
            if netbox_interface_name and netbox_interface_name in interface_ips:
                ipv4_address = interface_ips[netbox_interface_name]
                logger.info(
                    f"Interface {port_name} ({netbox_interface_name}) has IPv4 address: {ipv4_address}"
                )

            if ipv4_address:
                # If IPv4 address is available, configure the interface with it
                # Add base interface entry (similar to VLAN_INTERFACE and LOOPBACK_INTERFACE patterns)
                config["INTERFACE"][port_name] = {}
                # Add IP address suffixed entry
                config["INTERFACE"][f"{port_name}|{ipv4_address}"] = {}
                logger.info(
                    f"Configured interface {port_name} with IPv4 address {ipv4_address}"
                )
            else:
                # Add interface to INTERFACE section with ipv6_use_link_local_only enabled
                config["INTERFACE"][port_name] = {"ipv6_use_link_local_only": "enable"}
                logger.debug(
                    f"Configured interface {port_name} with IPv6 link-local only"
                )


def _get_transfer_role_ipv4_addresses(device):
    """Get IPv4 addresses from IP prefixes with 'transfer' role.

    Args:
        device: NetBox device object

    Returns:
        dict: Dictionary mapping interface names to their transfer role IPv4 addresses
              {
                  'interface_name': 'ip_address/prefix_length',
                  ...
              }
    """
    transfer_ips = {}

    try:
        # Use cached interfaces to avoid redundant API calls
        interfaces = get_cached_device_interfaces(device.id)

        # Bulk fetch all IP addresses for this device (single API call)
        all_ip_addresses = list(utils.nb.ipam.ip_addresses.filter(device_id=device.id))

        # Bulk fetch all transfer role prefixes (single API call)
        transfer_prefixes = list(utils.nb.ipam.prefixes.filter(role="transfer"))

        # Convert transfer prefixes to ipaddress network objects for efficient containment checks
        transfer_networks = []
        for prefix in transfer_prefixes:
            try:
                transfer_networks.append(ipaddress.ip_network(str(prefix.prefix)))
            except (ValueError, ipaddress.AddressValueError) as e:
                logger.debug(f"Invalid transfer prefix {prefix.prefix}: {e}")
                continue

        # Build a mapping from interface ID to interface object
        interface_map = {}
        for interface in interfaces:
            # Skip management interfaces and virtual interfaces
            if interface.mgmt_only or (
                hasattr(interface, "type")
                and interface.type
                and interface.type.value == "virtual"
            ):
                continue
            interface_map[interface.id] = interface

        # Process IP addresses and check if they belong to transfer role prefixes
        for ip_addr in all_ip_addresses:
            # Skip if IP not assigned to a valid interface
            if (
                not hasattr(ip_addr, "assigned_object_id")
                or not ip_addr.assigned_object_id
            ):
                continue

            if ip_addr.assigned_object_id not in interface_map:
                continue

            interface = interface_map[ip_addr.assigned_object_id]

            # Check if interface already has a transfer IP assigned
            if interface.name in transfer_ips:
                continue

            if ip_addr.address:
                try:
                    ip_obj = ipaddress.ip_interface(ip_addr.address)
                    if ip_obj.version == 4:
                        # Check if this IP belongs to any transfer role prefix
                        # Using in-memory containment check with ipaddress module
                        for transfer_net in transfer_networks:
                            if ip_obj.ip in transfer_net:
                                transfer_ips[interface.name] = ip_addr.address
                                logger.debug(
                                    f"Found transfer role IPv4 {ip_addr.address} on interface {interface.name} of device {device.name}"
                                )
                                break
                except (ValueError, ipaddress.AddressValueError):
                    # Skip invalid IP addresses
                    continue

    except Exception as e:
        logger.warning(
            f"Failed to get transfer role IPv4 addresses for device {device.name}: {e}"
        )

    return transfer_ips


def _has_direct_ipv4_address(port_name, interface_ips, netbox_interfaces):
    """Check if an interface has a direct IPv4 address assigned.

    Args:
        port_name: SONiC interface name (e.g., "Ethernet0")
        interface_ips: Dict mapping NetBox interface names to IPv4 addresses
        netbox_interfaces: Dict mapping SONiC names to NetBox interface info

    Returns:
        bool: True if interface has a direct IPv4 address, False otherwise
    """
    if not interface_ips or not netbox_interfaces:
        return False

    if port_name in netbox_interfaces:
        netbox_interface_name = netbox_interfaces[port_name]["netbox_name"]
        return netbox_interface_name in interface_ips

    return False


def _has_transfer_role_ipv4(port_name, transfer_ips, netbox_interfaces):
    """Check if an interface has an IPv4 from a transfer role prefix.

    Args:
        port_name: SONiC interface name (e.g., "Ethernet0")
        transfer_ips: Dict mapping NetBox interface names to transfer role IPv4 addresses
        netbox_interfaces: Dict mapping SONiC names to NetBox interface info

    Returns:
        bool: True if interface has a transfer role IPv4 address, False otherwise
    """
    if not transfer_ips or not netbox_interfaces:
        return False

    if port_name in netbox_interfaces:
        netbox_interface_name = netbox_interfaces[port_name]["netbox_name"]
        return netbox_interface_name in transfer_ips

    return False


def _is_untagged_vlan_member(port_name, vlan_info, netbox_interfaces):
    """Check if an interface is an untagged member of any VLAN.

    When an interface is an untagged VLAN member, BGP peering should happen
    over the VLAN interface (SVI) instead of the physical interface.

    Args:
        port_name: SONiC interface name (e.g., "Ethernet0")
        vlan_info: VLAN information dict with vlan_members structure
        netbox_interfaces: Dict mapping SONiC names to NetBox interface info

    Returns:
        bool: True if interface is an untagged VLAN member, False otherwise
    """
    if not vlan_info or not netbox_interfaces:
        return False

    # Get the NetBox interface name for this SONiC port
    if port_name not in netbox_interfaces:
        return False

    netbox_interface_name = netbox_interfaces[port_name]["netbox_name"]

    # Check all VLANs to see if this interface is an untagged member
    for vid, members in vlan_info.get("vlan_members", {}).items():
        if netbox_interface_name in members:
            tagging_mode = members[netbox_interface_name]
            if tagging_mode == "untagged":
                logger.debug(
                    f"Interface {port_name} ({netbox_interface_name}) is untagged member of VLAN {vid}"
                )
                return True

    return False


def _add_bgp_configurations(
    config,
    connected_interfaces,
    connected_portchannels,
    portchannel_info,
    device,
    device_as_mapping=None,
    interface_ips=None,
    netbox_interfaces=None,
    transfer_ips=None,
    netbox=None,
    vlan_info=None,
    vrf_info=None,
):
    """Add BGP configurations.

    Args:
        config: Configuration dictionary to update
        connected_interfaces: Set of connected interface names
        connected_portchannels: Set of connected port channel names
        portchannel_info: Port channel membership information
        device: NetBox device object
        device_as_mapping: Mapping of device names to AS numbers
        interface_ips: Dict of direct IPv4 addresses on interfaces
        netbox_interfaces: Dict mapping SONiC names to NetBox interface info
        transfer_ips: Dict of IPv4 addresses from transfer role prefixes
        netbox: NetBox API client for querying connected interface IPs
        vlan_info: VLAN information dict for checking untagged VLAN membership
        vrf_info: VRF information dict for interface VRF assignments
    """

    # Helper to get VRF name for an interface (defaults to "default")
    def get_vrf_for_interface(interface_name):
        if vrf_info and "interface_vrf_mapping" in vrf_info:
            return vrf_info["interface_vrf_mapping"].get(interface_name, "default")
        return "default"

    # Add BGP_NEIGHBOR_AF configuration for connected interfaces
    for port_name in config["PORT"]:
        has_direct_ipv4 = _has_direct_ipv4_address(
            port_name, interface_ips, netbox_interfaces
        )
        has_transfer_ipv4 = _has_transfer_role_ipv4(
            port_name, transfer_ips, netbox_interfaces
        )
        is_untagged_vlan_member = _is_untagged_vlan_member(
            port_name, vlan_info, netbox_interfaces
        )

        if (
            port_name in connected_interfaces
            and port_name not in portchannel_info["member_mapping"]
        ):
            # Skip interfaces that are untagged VLAN members - BGP peering happens over VLAN interface
            if is_untagged_vlan_member:
                logger.info(
                    f"Excluding interface {port_name} from BGP configuration (untagged VLAN member)"
                )
                continue

            # Include interfaces with transfer role IPv4 or no direct IPv4
            if has_transfer_ipv4 or not has_direct_ipv4:
                # Try to get the IPv4 address of the connected endpoint interface
                connected_ipv4 = None
                if netbox:
                    connected_ipv4 = get_connected_interface_ipv4_address(
                        device, port_name, netbox
                    )

                # For BGP_NEIGHBOR_AF, always use interface name like IPv6 does
                neighbor_id = port_name
                vrf_name = get_vrf_for_interface(port_name)

                ipv4_key = f"{vrf_name}|{neighbor_id}|{BGP_AF_IPV4_UNICAST}"
                config["BGP_NEIGHBOR_AF"][ipv4_key] = {"admin_status": "true"}

                # Only add ipv6_unicast if v6only would be true (no transfer role IPv4)
                if not has_transfer_ipv4:
                    ipv6_key = f"{vrf_name}|{neighbor_id}|{BGP_AF_IPV6_UNICAST}"
                    config["BGP_NEIGHBOR_AF"][ipv6_key] = {"admin_status": "true"}
                    logger.debug(
                        f"Added BGP_NEIGHBOR_AF with ipv4_unicast and ipv6_unicast for interface {port_name} (no direct IPv4)"
                    )
                else:
                    logger.debug(
                        f"Added BGP_NEIGHBOR_AF with ipv4_unicast only for interface {port_name} (transfer role IPv4, v6only=false)"
                    )

                # Add l2vpn_evpn only for switch-to-switch connections (default VRF)
                if vrf_name == "default":
                    connected_device = get_connected_device_for_sonic_interface(
                        device, port_name
                    )
                    is_switch_connection = (
                        connected_device
                        and hasattr(connected_device, "role")
                        and connected_device.role
                        and connected_device.role.slug in DEFAULT_SONIC_ROLES
                    )

                    # Check if interface has the required tag
                    tags = netbox_interfaces[port_name]["tags"]
                    has_l2vpn_tag = any(
                        tag.slug == BGP_AF_L2VPN_EVPN_TAG for tag in tags
                    )

                    if is_switch_connection or has_l2vpn_tag:
                        l2vpn_key = f"{vrf_name}|{neighbor_id}|l2vpn_evpn"
                        config["BGP_NEIGHBOR_AF"][l2vpn_key] = {"admin_status": "true"}
                        logger.debug(
                            f"Added BGP_NEIGHBOR_AF l2vpn_evpn for interface {port_name} "
                            f"(connected to {connected_device.name})"
                        )
                    else:
                        device_name = (
                            connected_device.name if connected_device else "unknown"
                        )
                        logger.debug(
                            f"Skipping l2vpn_evpn for interface {port_name} "
                            f"(connected device {device_name} is not a switch and no tag set)"
                        )
            elif has_direct_ipv4 and not has_transfer_ipv4:
                logger.info(
                    f"Excluding interface {port_name} from BGP detection (has direct IPv4 address, not transfer role)"
                )

    # Add BGP_NEIGHBOR_AF configuration for connected port channels
    for pc_name in connected_portchannels:
        # Skip port channels that are untagged VLAN members - BGP peering
        # happens over the VLAN interface, same as for physical interfaces
        if _is_untagged_vlan_member(pc_name, vlan_info, netbox_interfaces):
            logger.info(
                f"Excluding port channel {pc_name} from BGP configuration "
                f"(untagged VLAN member)"
            )
            continue

        # Try to get the IPv4 address of the connected endpoint interface for port channel
        connected_ipv4 = None
        if netbox:
            connected_ipv4 = get_connected_interface_ipv4_address(
                device, pc_name, netbox
            )

        # For BGP_NEIGHBOR_AF, always use port channel name like interfaces
        neighbor_id = pc_name
        vrf_name = get_vrf_for_interface(pc_name)

        ipv4_key = f"{vrf_name}|{neighbor_id}|{BGP_AF_IPV4_UNICAST}"
        ipv6_key = f"{vrf_name}|{neighbor_id}|{BGP_AF_IPV6_UNICAST}"
        config["BGP_NEIGHBOR_AF"][ipv4_key] = {"admin_status": "true"}
        config["BGP_NEIGHBOR_AF"][ipv6_key] = {"admin_status": "true"}

        # Add l2vpn_evpn only for switch-to-switch connections (default VRF)
        if vrf_name == "default":
            connected_device = get_connected_device_for_sonic_interface(device, pc_name)
            is_switch_connection = (
                connected_device
                and hasattr(connected_device, "role")
                and connected_device.role
                and connected_device.role.slug in DEFAULT_SONIC_ROLES
            )
            if is_switch_connection:
                l2vpn_key = f"{vrf_name}|{neighbor_id}|l2vpn_evpn"
                config["BGP_NEIGHBOR_AF"][l2vpn_key] = {"admin_status": "true"}
                logger.debug(
                    f"Added BGP_NEIGHBOR_AF l2vpn_evpn for port channel {pc_name} "
                    f"(connected to switch {connected_device.name})"
                )
            else:
                device_name = connected_device.name if connected_device else "unknown"
                logger.debug(
                    f"Skipping l2vpn_evpn for port channel {pc_name} "
                    f"(connected device {device_name} is not a switch)"
                )

    # Add BGP_NEIGHBOR configuration for connected interfaces
    for port_name in config["PORT"]:
        has_direct_ipv4 = _has_direct_ipv4_address(
            port_name, interface_ips, netbox_interfaces
        )
        has_transfer_ipv4 = _has_transfer_role_ipv4(
            port_name, transfer_ips, netbox_interfaces
        )
        is_untagged_vlan_member = _is_untagged_vlan_member(
            port_name, vlan_info, netbox_interfaces
        )

        if (
            port_name in connected_interfaces
            and port_name not in portchannel_info["member_mapping"]
        ):
            # Skip interfaces that are untagged VLAN members - BGP peering happens over VLAN interface
            if is_untagged_vlan_member:
                logger.info(
                    f"Excluding interface {port_name} from BGP_NEIGHBOR configuration (untagged VLAN member)"
                )
                continue

            # Include interfaces with transfer role IPv4 or no direct IPv4
            if has_transfer_ipv4 or not has_direct_ipv4:
                # Try to get the IPv4 address of the connected endpoint interface
                connected_ipv4 = None
                if netbox:
                    connected_ipv4 = get_connected_interface_ipv4_address(
                        device, port_name, netbox
                    )

                # Get VRF for this interface
                vrf_name = get_vrf_for_interface(port_name)

                # Use the connected interface's IPv4 address if available, otherwise use interface name
                if connected_ipv4:
                    neighbor_key = f"{vrf_name}|{connected_ipv4}"
                    logger.debug(
                        f"Using connected interface IPv4 address {connected_ipv4} for BGP neighbor on {port_name}"
                    )
                else:
                    neighbor_key = f"{vrf_name}|{port_name}"
                    logger.debug(
                        f"No connected interface IPv4 found, using interface name {port_name} for BGP neighbor"
                    )

                # Determine peer_type based on connected device AS
                peer_type = "external"  # Default
                connected_device = get_connected_device_for_sonic_interface(
                    device, port_name
                )
                if connected_device:
                    peer_type = _determine_peer_type(
                        device, connected_device, device_as_mapping
                    )

                # Set v6only based on whether interface has transfer role IPv4
                # - Transfer role IPv4: v6only=false (dual-stack BGP)
                # - No direct IPv4: v6only=true (IPv6-only BGP)
                # - Non-default VRF: no v6only parameter
                bgp_neighbor_config = {
                    "peer_type": peer_type,
                }
                if vrf_name == "default":
                    bgp_neighbor_config["v6only"] = (
                        "false" if has_transfer_ipv4 else "true"
                    )

                # If using IP address as key, also store the local address
                if connected_ipv4:
                    # Get the local interface IPv4 address
                    local_ipv4 = None
                    if port_name in netbox_interfaces:
                        netbox_interface_name = netbox_interfaces[port_name][
                            "netbox_name"
                        ]
                        if interface_ips and netbox_interface_name in interface_ips:
                            local_ipv4 = interface_ips[netbox_interface_name].split(
                                "/"
                            )[0]
                        elif transfer_ips and netbox_interface_name in transfer_ips:
                            local_ipv4 = transfer_ips[netbox_interface_name].split("/")[
                                0
                            ]

                    if local_ipv4:
                        bgp_neighbor_config["local_addr"] = local_ipv4

                config["BGP_NEIGHBOR"][neighbor_key] = bgp_neighbor_config

                if has_transfer_ipv4:
                    logger.debug(
                        f"Added BGP_NEIGHBOR for interface {port_name} (transfer role IPv4, v6only=false)"
                    )
                else:
                    logger.debug(
                        f"Added BGP_NEIGHBOR for interface {port_name} (no direct IPv4, v6only=true)"
                    )

    # Add BGP_NEIGHBOR configuration for connected port channels
    for pc_name in connected_portchannels:
        # Skip port channels that are untagged VLAN members - BGP peering
        # happens over the VLAN interface, same as for physical interfaces
        if _is_untagged_vlan_member(pc_name, vlan_info, netbox_interfaces):
            logger.info(
                f"Excluding port channel {pc_name} from BGP_NEIGHBOR "
                f"configuration (untagged VLAN member)"
            )
            continue

        # Try to get the IPv4 address of the connected endpoint interface for port channel
        connected_ipv4 = None
        if netbox:
            connected_ipv4 = get_connected_interface_ipv4_address(
                device, pc_name, netbox
            )

        # Get VRF for this port channel
        vrf_name = get_vrf_for_interface(pc_name)

        # Use the connected interface's IPv4 address if available, otherwise use port channel name
        if connected_ipv4:
            neighbor_key = f"{vrf_name}|{connected_ipv4}"
            logger.debug(
                f"Using connected interface IPv4 address {connected_ipv4} for BGP neighbor on {pc_name}"
            )
        else:
            neighbor_key = f"{vrf_name}|{pc_name}"
            logger.debug(
                f"No connected interface IPv4 found, using port channel name {pc_name} for BGP neighbor"
            )

        # Determine peer_type based on connected device AS
        peer_type = "external"  # Default
        connected_device = get_connected_device_for_sonic_interface(device, pc_name)
        if connected_device:
            peer_type = _determine_peer_type(
                device, connected_device, device_as_mapping
            )

        bgp_neighbor_config = {
            "peer_type": peer_type,
        }
        if vrf_name == "default":
            bgp_neighbor_config["v6only"] = "true"

        # If using IP address as key, also store the local address
        if connected_ipv4:
            # For port channels, get the local IPv4 address from interface IPs
            # Note: Port channels don't have direct IP assignments in NetBox,
            # so we use the connected interface IP logic
            local_ipv4 = None
            # Port channels don't have NetBox interface entries,
            # so we skip local_addr for port channels for now
            # TODO: Implement port channel local address lookup if needed

        config["BGP_NEIGHBOR"][neighbor_key] = bgp_neighbor_config

    # Add BGP configuration for VLAN interfaces (SVIs) based on peer IP addresses
    # For each VLAN interface with IP addresses, find the connected peer interfaces
    # and use their IP addresses (direct IP or FHRP VIP) as BGP neighbors
    if vlan_info and "vlan_interfaces" in vlan_info and "vlan_members" in vlan_info:
        for vid, vlan_interface_data in vlan_info["vlan_interfaces"].items():
            if "addresses" not in vlan_interface_data:
                continue

            addresses = vlan_interface_data["addresses"]
            if not addresses:
                continue

            # Address families the local SVI can source. A numbered BGP
            # session only comes up when the SVI itself carries a routable
            # address in that family, so an IPv4-only SVI must not emit an
            # IPv6 numbered neighbor (and vice versa); link-local-only
            # addresses do not count (see is_numbered_neighbor_address).
            local_address_families = {
                version
                for version in (4, 6)
                if any(
                    is_numbered_neighbor_address(addr, version) for addr in addresses
                )
            }
            if not local_address_families:
                logger.debug(
                    f"VLAN {vid} SVI has no routable IP address, "
                    f"skipping BGP configuration"
                )
                continue

            # Find untagged member interfaces for this VLAN
            # Only untagged members are relevant for VLAN BGP neighbors
            if vid not in vlan_info["vlan_members"]:
                logger.debug(
                    f"No VLAN members found for VLAN {vid}, skipping BGP configuration"
                )
                continue

            vlan_members = vlan_info["vlan_members"][vid]
            untagged_members = [
                iface_name
                for iface_name, tagging_mode in vlan_members.items()
                if tagging_mode == "untagged"
            ]

            if not untagged_members:
                logger.debug(
                    f"No untagged members found for VLAN {vid}, skipping BGP configuration"
                )
                continue

            # For each untagged member interface, get the peer IP address
            # and create BGP neighbor with the peer IP (not local VLAN IP!)
            peer_ips_found = set()  # Track unique peer IPs to avoid duplicates

            for netbox_iface_name in untagged_members:
                # Convert NetBox interface name to SONiC name
                sonic_iface_name = None
                if netbox_interfaces:
                    for sonic_name, iface_info in netbox_interfaces.items():
                        if iface_info.get("netbox_name") == netbox_iface_name:
                            sonic_iface_name = sonic_name
                            break

                if not sonic_iface_name:
                    logger.debug(
                        f"Could not find SONiC name for NetBox interface {netbox_iface_name} "
                        f"in VLAN {vid}, skipping"
                    )
                    continue

                # Look up both peer address families in a single NetBox
                # round-trip (direct IP first, then FHRP VIP), then keep only
                # the families the local SVI can actually source. A dual-stack
                # peer yields one neighbor per address family.
                peer_ip_afs = []
                if netbox:
                    peer_ipv4, peer_ipv6 = get_connected_interface_ip_addresses(
                        device, sonic_iface_name, netbox, resolve_lag_members=True
                    )
                    if peer_ipv4 and 4 in local_address_families:
                        peer_ip_afs.append((peer_ipv4, BGP_AF_IPV4_UNICAST))
                    if peer_ipv6 and 6 in local_address_families:
                        peer_ip_afs.append((peer_ipv6, BGP_AF_IPV6_UNICAST))

                if not peer_ip_afs:
                    logger.debug(
                        f"No peer IP address found for interface {sonic_iface_name} "
                        f"(NetBox: {netbox_iface_name}) in VLAN {vid}"
                    )
                    continue

                for peer_ip, address_family in peer_ip_afs:
                    # Avoid duplicate peer IPs across multiple untagged members
                    if peer_ip in peer_ips_found:
                        logger.debug(
                            f"Peer IP {peer_ip} already configured for VLAN {vid}, "
                            f"skipping duplicate from interface {sonic_iface_name}"
                        )
                        continue

                    peer_ips_found.add(peer_ip)

                    # Get VRF for the VLAN interface (e.g., Vlan100)
                    vlan_interface_name = f"Vlan{vid}"
                    vrf_name = get_vrf_for_interface(vlan_interface_name)

                    # Create BGP neighbor with peer IP address (FHRP VIP or direct IP)
                    neighbor_key = f"{vrf_name}|{peer_ip}"

                    # Determine peer_type - for VLAN interfaces, default to external
                    peer_type = "external"

                    # The neighbor is reached over a numbered (global) address, so
                    # v6only does not apply; set it to false for the default VRF.
                    bgp_neighbor_config = {
                        "peer_type": peer_type,
                    }
                    if vrf_name == "default":
                        bgp_neighbor_config["v6only"] = "false"

                    config["BGP_NEIGHBOR"][neighbor_key] = bgp_neighbor_config

                    # Add BGP_NEIGHBOR_AF for the matching address family
                    af_key = f"{vrf_name}|{peer_ip}|{address_family}"
                    config["BGP_NEIGHBOR_AF"][af_key] = {"admin_status": "true"}

                    logger.info(
                        f"Added BGP neighbor configuration for VLAN {vid} using peer IP {peer_ip} "
                        f"({address_family}) from connected interface {sonic_iface_name} "
                        f"(NetBox: {netbox_iface_name})"
                    )

            if not peer_ips_found:
                logger.warning(
                    f"No peer IP addresses found for any untagged member of VLAN {vid}, "
                    f"no BGP neighbors configured"
                )


def _get_connected_device_for_interface(device, interface_name):
    """Get the connected device for a given interface name.

    Args:
        device: NetBox device object
        interface_name: SONiC interface name (e.g., "Ethernet0")

    Returns:
        NetBox device object or None if not found
    """
    return get_connected_device_for_sonic_interface(device, interface_name)


def _determine_peer_type(local_device, connected_device, device_as_mapping=None):
    """Determine BGP peer type (internal/external) based on AS number comparison.

    Args:
        local_device: Local NetBox device object
        connected_device: Connected NetBox device object
        device_as_mapping: Dict mapping device IDs to pre-calculated AS numbers

    Returns:
        str: "internal" if AS numbers match, "external" otherwise
    """
    try:
        # Get local AS number
        local_as = None
        if device_as_mapping and local_device.id in device_as_mapping:
            local_as = device_as_mapping[local_device.id]
        elif local_device.primary_ip4:
            local_as = calculate_local_asn_from_ipv4(
                str(local_device.primary_ip4.address)
            )

        # Get connected device AS number
        connected_as = None
        if device_as_mapping and connected_device.id in device_as_mapping:
            connected_as = device_as_mapping[connected_device.id]
        elif connected_device.primary_ip4:
            # If not in mapping (e.g., not in a spine/superspine group),
            # calculate AS directly from IPv4 address
            connected_as = calculate_local_asn_from_ipv4(
                str(connected_device.primary_ip4.address)
            )

        # Compare AS numbers
        if local_as and connected_as and local_as == connected_as:
            return "internal"
        else:
            return "external"

    except Exception as e:
        logger.debug(
            f"Could not determine peer type between {local_device.name} and {connected_device.name}: {e}"
        )
        return "external"  # Default to external on error


def _load_metalbox_devices_cache():
    """Load all metalbox devices with their interfaces and IPs into cache.

    This function performs bulk fetching at the start of sync to avoid
    repeated queries per device. It loads all metalbox devices, their
    interfaces, and IP addresses in a single pass.
    """
    global _metalbox_devices_cache

    logger.debug("Loading metalbox devices cache...")
    _metalbox_devices_cache = {}

    try:
        # Bulk fetch all metalbox devices
        metalbox_devices = list(utils.nb.dcim.devices.filter(role="metalbox"))
        logger.debug(f"Found {len(metalbox_devices)} metalbox devices")

        for metalbox in metalbox_devices:
            metalbox_data = {
                "device": metalbox,
                "interfaces": {},
            }

            # Bulk fetch all interfaces for this metalbox
            try:
                interfaces = list(
                    utils.nb.dcim.interfaces.filter(device_id=metalbox.id)
                )
                logger.debug(
                    f"Metalbox {metalbox.name} has {len(interfaces)} interfaces"
                )

                for interface in interfaces:
                    # Skip management-only interfaces
                    if hasattr(interface, "mgmt_only") and interface.mgmt_only:
                        continue

                    # Check if this is a VLAN interface (SVI)
                    is_vlan_interface = (
                        hasattr(interface, "type")
                        and interface.type
                        and interface.type.value == "virtual"
                        and interface.name.startswith("Vlan")
                    )

                    # Bulk fetch IP addresses for this interface
                    ip_addresses = list(
                        utils.nb.ipam.ip_addresses.filter(
                            assigned_object_id=interface.id,
                        )
                    )

                    # Store interface with its IPs
                    metalbox_data["interfaces"][interface.id] = {
                        "interface": interface,
                        "is_vlan": is_vlan_interface,
                        "ips": [ip_addr for ip_addr in ip_addresses if ip_addr.address],
                    }

            except Exception as e:
                logger.warning(
                    f"Could not fetch interfaces for metalbox {metalbox.name}: {e}"
                )

            _metalbox_devices_cache[metalbox.id] = metalbox_data

        logger.info(
            f"Loaded metalbox cache with {len(_metalbox_devices_cache)} devices"
        )

    except Exception as e:
        logger.warning(f"Could not load metalbox devices cache: {e}")
        _metalbox_devices_cache = {}


def _get_metalbox_ip_for_device(device):
    """Get Metalbox IP for a SONiC device based on OOB connection.

    Returns the IP address of the metalbox device interface that is connected to the
    OOB switch. If VLANs are used, returns the IP of the VLAN interface where the
    SONiC switch management interface (eth0) has access.

    This IP is used for both NTP and DNS services.

    Uses the pre-loaded metalbox devices cache for optimal performance.

    Args:
        device: SONiC device object

    Returns:
        str: IP address of the Metalbox or None if not found
    """
    # Check cache first
    if device.id in _metalbox_ip_cache:
        logger.debug(f"Using cached metalbox IP for device {device.name}")
        return _metalbox_ip_cache[device.id]

    try:
        # Get the OOB IP configuration for this SONiC device
        oob_ip_result = get_device_oob_ip(device)
        if not oob_ip_result:
            logger.debug(f"No OOB IP found for device {device.name}")
            _metalbox_ip_cache[device.id] = None
            return None

        oob_ip, prefix_len = oob_ip_result
        logger.debug(f"Device {device.name} has OOB IP {oob_ip}/{prefix_len}")

        # Find the network/subnet that contains this OOB IP
        from ipaddress import IPv4Network, IPv4Address

        device_network = IPv4Network(f"{oob_ip}/{prefix_len}", strict=False)

        # Use the pre-loaded metalbox devices cache
        if _metalbox_devices_cache is None:
            logger.warning(
                "Metalbox devices cache not loaded - call _load_metalbox_devices_cache() first"
            )
            _metalbox_ip_cache[device.id] = None
            return None

        # Iterate through cached metalbox devices
        for metalbox_id, metalbox_data in _metalbox_devices_cache.items():
            metalbox = metalbox_data["device"]
            logger.debug(f"Checking metalbox device {metalbox.name} for services")

            # Iterate through cached interfaces for this metalbox
            for interface_id, interface_data in metalbox_data["interfaces"].items():
                interface = interface_data["interface"]
                is_vlan_interface = interface_data["is_vlan"]

                # Check all cached IP addresses for this interface
                for ip_addr in interface_data["ips"]:
                    # Extract IP address without prefix
                    ip_only = ip_addr.address.split("/")[0]

                    # Check if it's IPv4 and in the same network as the SONiC device
                    try:
                        metalbox_ip = IPv4Address(ip_only)
                        if metalbox_ip in device_network:
                            interface_type = (
                                "VLAN interface" if is_vlan_interface else "interface"
                            )
                            logger.info(
                                f"Found Metalbox {ip_only} on {metalbox.name} "
                                f"{interface_type} {interface.name} for SONiC device {device.name}"
                            )
                            # Cache the result
                            _metalbox_ip_cache[device.id] = ip_only
                            return ip_only
                    except ValueError:
                        # Skip non-IPv4 addresses
                        continue

        logger.warning(f"No suitable Metalbox found for SONiC device {device.name}")
        # Cache None result to avoid repeated lookups
        _metalbox_ip_cache[device.id] = None
        return None

    except Exception as e:
        logger.warning(f"Could not determine Metalbox IP for device {device.name}: {e}")
        # Cache None result to avoid repeated lookups
        _metalbox_ip_cache[device.id] = None
        return None


def _get_impossible_next_hop_reason(address, oob_ip, network) -> Optional[str]:
    """Return why an IPv4 address can never be the mgmt next hop.

    Link-local addresses are not rejected: they are valid gateways in a
    link-local OOB network.

    Args:
        address: IPv4Address to check
        oob_ip: OOB IP address of the device
        network: OOB network of the device

    Returns:
        str: Reason for the log message, or None if the address is possible
    """
    if address == ipaddress.ip_address(oob_ip):
        return "the OOB IP of the switch itself"
    if address.is_unspecified:
        return "the unspecified address"
    if address.is_loopback:
        return "a loopback address"
    if address.is_multicast:
        return "a multicast address"
    if address == ipaddress.IPv4Address("255.255.255.255"):
        return "the limited broadcast address"
    # A /31 has no network and broadcast address, both are usable peers
    if network.prefixlen < 31:
        if address == network.network_address:
            return f"the network address of the OOB network {network}"
        if address == network.broadcast_address:
            return f"the broadcast address of the OOB network {network}"
    return None


def _get_mgmt_gateway_override(device, oob_ip, prefix_len) -> Optional[str]:
    """Return the mgmt default gateway set in the device's config context.

    The value of MGMT_GATEWAY_CONTEXT_KEY is an IPv4 address; a prefix length
    is accepted and dropped. An unusable value, including an address that can
    never be a next hop, is ignored with a warning rather than failing the
    whole config generation. Any other address outside the OOB network is used
    as given, with a warning.

    Args:
        device: SONiC device object
        oob_ip: OOB IP address of the device
        prefix_len: Prefix length of the OOB network

    Returns:
        str: IPv4 address without prefix length, or None if the Metalbox IP
             applies
    """
    context = getattr(device, "config_context", None)
    if not isinstance(context, dict):
        return None

    raw = context.get(MGMT_GATEWAY_CONTEXT_KEY)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None

    interface = None
    # Parse strings only: ip_interface() also accepts integers (42 -> 0.0.0.42)
    if isinstance(raw, str):
        try:
            interface = ipaddress.ip_interface(raw.strip())
        except ValueError:
            pass

    if interface is None or interface.version != 4:
        logger.warning(
            f"Ignoring {MGMT_GATEWAY_CONTEXT_KEY} value {raw!r} for device {device.name}: "
            f"not an IPv4 address; using the MetalBox IP as mgmt gateway"
        )
        return None

    network = ipaddress.ip_network(f"{oob_ip}/{prefix_len}", strict=False)
    reason = _get_impossible_next_hop_reason(interface.ip, oob_ip, network)
    if reason is not None:
        logger.warning(
            f"Ignoring {MGMT_GATEWAY_CONTEXT_KEY} value {raw!r} for device {device.name}: "
            f"{reason}; using the MetalBox IP as mgmt gateway"
        )
        return None

    gateway = str(interface.ip)
    if interface.ip not in network:
        logger.warning(
            f"{MGMT_GATEWAY_CONTEXT_KEY} {gateway} for device {device.name} is outside "
            f"the OOB network {network}; the mgmt default route may be unreachable"
        )

    logger.info(
        f"Using {MGMT_GATEWAY_CONTEXT_KEY} {gateway} as mgmt default gateway "
        f"for SONiC device {device.name}"
    )
    return gateway


def _add_ntp_configuration(config, device):
    """Add NTP_SERVER configuration to device config.

    Each SONiC switch gets exactly one NTP server - the IP address of the
    metalbox device interface connected to the OOB switch.
    """
    try:
        # Get the Metalbox IP for this device
        metalbox_ip = _get_metalbox_ip_for_device(device)

        if metalbox_ip:
            # Add single NTP server configuration
            config["NTP_SERVER"][metalbox_ip] = {
                "maxpoll": "10",
                "minpoll": "6",
                "prefer": "false",
            }
            logger.info(f"Added NTP server {metalbox_ip} to SONiC device {device.name}")
        else:
            logger.warning(f"No NTP server found for SONiC device {device.name}")

    except Exception as e:
        logger.warning(f"Could not add NTP configuration to device {device.name}: {e}")


def clear_metalbox_ip_cache():
    """Clear the metalbox IP cache. Should be called at the start of sync_sonic."""
    global _metalbox_ip_cache
    _metalbox_ip_cache = {}
    logger.debug("Cleared metalbox IP cache")


def clear_metalbox_devices_cache():
    """Clear the metalbox devices cache. Should be called at the start of sync_sonic."""
    global _metalbox_devices_cache
    _metalbox_devices_cache = None
    logger.debug("Cleared metalbox devices cache")


def _add_dns_configuration(config, device):
    """Add DNS_NAMESERVER configuration to device config.

    Each SONiC switch gets exactly one DNS server - the IP address of the
    metalbox device interface connected to the OOB switch.
    """
    try:
        # Get the Metalbox IP for this device
        metalbox_ip = _get_metalbox_ip_for_device(device)

        if metalbox_ip:
            # Add single DNS server configuration
            config["DNS_NAMESERVER"][metalbox_ip] = {}
            logger.info(f"Added DNS server {metalbox_ip} to SONiC device {device.name}")
        else:
            logger.warning(f"No DNS server found for SONiC device {device.name}")

    except Exception as e:
        logger.warning(f"Could not add DNS configuration to device {device.name}: {e}")


def clear_all_caches():
    """Clear all caches in config_generator module."""
    clear_metalbox_ip_cache()
    clear_metalbox_devices_cache()
    clear_port_config_cache()
    _get_conductor_bgp_max_paths.cache_clear()
    logger.debug("Cleared all config_generator caches")


def _add_vlan_configuration(config, vlan_info, netbox_interfaces, device):
    """Add VLAN configuration from NetBox."""
    # Build reverse mapping once: NetBox interface name -> SONiC interface name (O(1) lookups)
    netbox_name_to_sonic = {
        info["netbox_name"]: sonic_name
        for sonic_name, info in netbox_interfaces.items()
    }

    # Add VLAN configuration
    for vid, vlan_data in vlan_info["vlans"].items():
        vlan_name = f"Vlan{vid}"

        # Get member ports for this VLAN and convert interface names
        members = []
        if vid in vlan_info["vlan_members"]:
            for netbox_interface_name in vlan_info["vlan_members"][vid].keys():
                # Convert NetBox interface name to SONiC format using O(1) lookup
                sonic_interface_name = netbox_name_to_sonic.get(netbox_interface_name)
                if not sonic_interface_name:
                    logger.warning(
                        f"Interface {netbox_interface_name} not found in mapping"
                    )
                    continue
                members.append(sonic_interface_name)

        config["VLAN"][vlan_name] = {
            "admin_status": "up",
            "autostate": "enable",
            "members": members,
            "vlanid": str(vid),
        }

    # Add VLAN members
    for vid, members in vlan_info["vlan_members"].items():
        vlan_name = f"Vlan{vid}"
        for netbox_interface_name, tagging_mode in members.items():
            # Convert NetBox interface name to SONiC format using O(1) lookup
            sonic_interface_name = netbox_name_to_sonic.get(netbox_interface_name)
            if not sonic_interface_name:
                logger.warning(
                    f"Interface {netbox_interface_name} not found in mapping"
                )
                continue
            # Create VLAN_MEMBER key in format "Vlan<vid>|<port_name>"
            member_key = f"{vlan_name}|{sonic_interface_name}"
            config["VLAN_MEMBER"][member_key] = {"tagging_mode": tagging_mode}

    # Add VLAN interfaces (SVIs)
    for vid, interface_data in vlan_info["vlan_interfaces"].items():
        vlan_name = f"Vlan{vid}"
        if "addresses" in interface_data and interface_data["addresses"]:
            # Add the VLAN interface
            config["VLAN_INTERFACE"][vlan_name] = {"admin_status": "up"}

            # Add IP configuration for each address (IPv4 and IPv6)
            for address in interface_data["addresses"]:
                ip_key = f"{vlan_name}|{address}"
                config["VLAN_INTERFACE"][ip_key] = {}


def _add_loopback_configuration(config, loopback_info):
    """Add Loopback configuration from NetBox."""
    for loopback_name, loopback_data in loopback_info["loopbacks"].items():
        # Add the Loopback interface
        config["LOOPBACK"][loopback_name] = {"admin_status": "up"}

        # Add base Loopback interface entry
        config["LOOPBACK_INTERFACE"][loopback_name] = {}

        # Add IP configuration for each address (IPv4 and IPv6)
        for address in loopback_data["addresses"]:
            ip_key = f"{loopback_name}|{address}"
            config["LOOPBACK_INTERFACE"][ip_key] = {}

        # Add BGP_GLOBALS_AF_NETWORK configuration for Loopback0 devices
        if loopback_name == "Loopback0":
            for address in loopback_data["addresses"]:
                # Determine if this is IPv4 or IPv6 and set appropriate address family
                try:
                    ip_obj = ipaddress.ip_interface(address)
                    if ip_obj.version == 4:
                        af_key = f"default|ipv4_unicast|{address}"
                    elif ip_obj.version == 6:
                        af_key = f"default|ipv6_unicast|{address}"
                    else:
                        continue

                    config["BGP_GLOBALS_AF_NETWORK"][af_key] = {}
                except ValueError:
                    logger.warning(f"Invalid IP address format: {address}")
                    continue


def _get_vrf_info(device):
    """Get VRF configuration from NetBox interfaces.

    Args:
        device: NetBox device object

    Returns:
        dict: Dictionary with VRF configuration:
            {
                "vrfs": {
                    "Vrf42": {"table_id": 42},
                    "VrfStorage": {"vni": 2001}
                },
                "interface_vrf_mapping": {
                    "Ethernet0": "Vrf42",
                    "Ethernet4": "VrfStorage"
                }
            }

    Supports two VRF naming conventions:
        Option 1: Name: vrfStorage, RD: 2001
            - RD is a pure number, use it as VNI
            - VRF name is used as SONIC VRF name
        Option 2: Name: vrf2001, RD: vrfStorage
            - Name contains number, use it as VNI
            - RD is used as SONIC VRF name
    """
    vrf_info = {"vrfs": {}, "interface_vrf_mapping": {}}

    try:
        # Get all interfaces for this device
        interfaces = get_cached_device_interfaces(device.id)

        for interface in interfaces:
            # Check if interface has a VRF assigned
            if not hasattr(interface, "vrf") or not interface.vrf:
                continue

            try:
                vrf_name_str = str(interface.vrf.name)
                sonic_vrf_name = None
                vrf_table_id = None
                vrf_vni = None

                # Check if VRF has an RD (Route Distinguisher)
                vrf_rd = getattr(interface.vrf, "rd", None)

                # Check if RD is a pure number
                rd_is_number = False
                rd_number = None
                if vrf_rd:
                    try:
                        rd_number = int(str(vrf_rd))
                        rd_is_number = True
                    except ValueError:
                        rd_is_number = False

                # Try to extract VRF number from VRF name (e.g., "vrf42" -> 42)
                name_match = re.match(r"^vrf(\d+)$", vrf_name_str, re.IGNORECASE)

                # Option 1: RD is a pure number (e.g., Name: vrfStorage, RD: 2001)
                # Use RD as VNI, VRF name as SONIC VRF name
                if rd_is_number and rd_number:
                    sonic_vrf_name = vrf_name_str
                    vrf_vni = rd_number
                    logger.debug(
                        f"VRF '{vrf_name_str}' has numeric RD {rd_number}, using as VNI"
                    )

                # Option 2: Name contains number and has non-numeric RD
                # (e.g., Name: vrf2001, RD: vrfStorage)
                # Use number from name as VNI, RD as SONIC VRF name
                elif name_match:
                    vrf_number = int(name_match.group(1))

                    if vrf_rd and not rd_is_number:
                        # RD is text, use as SONIC VRF name, number as VNI
                        sonic_vrf_name = str(vrf_rd)
                        vrf_vni = vrf_number
                        logger.debug(
                            f"VRF '{vrf_name_str}' has text RD '{sonic_vrf_name}', "
                            f"using name number {vrf_number} as VNI"
                        )
                    elif not vrf_rd:
                        # No RD: use Vrf<number> as SONIC VRF name, number as table_id
                        sonic_vrf_name = f"Vrf{vrf_number}"
                        vrf_table_id = vrf_number

                # Fallback: VRF name doesn't match pattern, try to use RD as name
                elif vrf_rd:
                    sonic_vrf_name = str(vrf_rd)
                    logger.debug(
                        f"Using VRF RD '{sonic_vrf_name}' as SONiC VRF name for interface {interface.name}"
                    )
                else:
                    logger.warning(
                        f"Interface {interface.name} on device {device.name} has VRF '{vrf_name_str}' "
                        f"that doesn't match pattern 'vrf<number>' and has no RD set"
                    )
                    continue

                # Convert NetBox interface name to SONiC format
                sonic_interface_name = convert_netbox_interface_to_sonic(
                    interface, device
                )

                # Add VRF definition if not already present
                if sonic_vrf_name not in vrf_info["vrfs"]:
                    vrf_data = {}
                    if vrf_table_id is not None:
                        vrf_data["table_id"] = vrf_table_id
                        logger.debug(
                            f"Added VRF definition: {sonic_vrf_name} with table ID {vrf_table_id}"
                        )
                    if vrf_vni is not None:
                        vrf_data["vni"] = vrf_vni
                        logger.debug(
                            f"Added VRF definition: {sonic_vrf_name} with VNI {vrf_vni}"
                        )
                    if not vrf_data:
                        logger.debug(
                            f"Added VRF definition: {sonic_vrf_name} (no table ID or VNI)"
                        )
                    vrf_info["vrfs"][sonic_vrf_name] = vrf_data

                # Add interface to VRF mapping
                vrf_info["interface_vrf_mapping"][sonic_interface_name] = sonic_vrf_name
                logger.debug(
                    f"Mapped interface {sonic_interface_name} to VRF {sonic_vrf_name} "
                    f"for device {device.name}"
                )

            except Exception as e:
                logger.warning(
                    f"Error processing VRF for interface {interface.name} on device {device.name}: {e}"
                )
                continue

    except Exception as e:
        logger.warning(f"Could not get VRF information for device {device.name}: {e}")

    return vrf_info


def _parse_bgp_max_paths(value):
    """Return value as an int when it is a valid multipath limit, else None."""
    # bool is a subclass of int, so it has to be rejected first.
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        limit = value
    elif isinstance(value, str):
        match = BGP_MAX_PATHS_PATTERN.fullmatch(value.strip())
        if match is None:
            return None
        limit = int(match.group(1))
    else:
        return None
    if BGP_MAX_PATHS_MIN <= limit <= BGP_MAX_PATHS_MAX:
        return limit
    return None


@functools.cache
def _get_conductor_bgp_max_paths():
    """Return the limit SONIC_BGP_MAX_PATHS sets, or None when it is invalid.

    The setting is the same for every device and field, so it is validated
    once and an invalid value is reported once, without a device name.
    clear_all_caches resets the result, which makes that once per sync run.
    """
    value = settings.SONIC_BGP_MAX_PATHS
    limit = _parse_bgp_max_paths(value)
    if limit is None:
        logger.warning(
            f"Ignoring invalid SONIC_BGP_MAX_PATHS value {value!r}: "
            f"expected an integer from {BGP_MAX_PATHS_MIN} to {BGP_MAX_PATHS_MAX}, "
            f"using {DEFAULT_BGP_MAX_PATHS} instead"
        )
    return limit


def _get_bgp_max_paths(device, field):
    """Return the default-VRF limit for field as a string.

    field is one of BGP_MAX_PATHS_FIELDS.
    """
    custom_fields = getattr(device, "custom_fields", None)
    sonic_parameters = (
        custom_fields.get("sonic_parameters")
        if isinstance(custom_fields, dict)
        else None
    )
    if not isinstance(sonic_parameters, dict):
        sonic_parameters = {}
    config_context = getattr(device, "config_context", None)
    if not isinstance(config_context, dict):
        config_context = {}
    segment_key = f"_segment_bgp_{field}"

    netbox_sources = (
        (f"sonic_parameters.{field}", sonic_parameters.get(field)),
        (segment_key, config_context.get(segment_key)),
    )
    for label, value in netbox_sources:
        if value is None:
            continue
        limit = _parse_bgp_max_paths(value)
        if limit is None:
            logger.warning(
                f"Ignoring invalid {label} value {value!r} for device {device.name}: "
                f"expected an integer from {BGP_MAX_PATHS_MIN} to {BGP_MAX_PATHS_MAX}"
            )
            continue
        logger.debug(f"Using {field}={limit} from {label} for device {device.name}")
        return str(limit)

    limit = _get_conductor_bgp_max_paths()
    if limit is None:
        limit = DEFAULT_BGP_MAX_PATHS
    return str(limit)


def _add_default_vrf_configuration(config, device, device_as_mapping=None):
    """Add the configuration of the default VRF to config.

    The tables written here are owned, so their base content is dropped before
    this runs and the default VRF has to be regenerated from policy —
    _add_vrf_configuration only writes entries for the VRFs NetBox carries, so
    without this the default VRF loses its BGP attributes, stops advertising
    its routes into EVPN and stops redistributing the routes of its directly
    attached networks into BGP.

    Each entry is assigned wholesale, so pre-existing fields from
    config_db.json do not survive regen (see the ownership model on
    generate_sonic_config); the tables themselves are merged per key, as
    _add_vrf_configuration adds its per-VRF entries to them afterwards.

    max_ebgp_paths and max_ibgp_paths of the IPv4 and IPv6 unicast address
    families are resolved per device and per field, first valid value wins:
    sonic_parameters.max_ebgp_paths / max_ibgp_paths in the device's custom
    fields, then _segment_bgp_max_ebgp_paths / _segment_bgp_max_ibgp_paths in
    its config context, then the conductor-wide SONIC_BGP_MAX_PATHS, then
    DEFAULT_BGP_MAX_PATHS. An invalid value is skipped with a warning: per
    device for the NetBox sources, once per sync run for SONIC_BGP_MAX_PATHS.

    Args:
        config: Configuration dictionary to update
        device: NetBox device object
        device_as_mapping: Dict mapping device IDs to pre-calculated AS numbers
            for spine/superspine groups
    """
    config["VRF"]["default"] = dict(DEFAULT_VRF_VRF)
    config["BGP_GLOBALS"]["default"] = dict(DEFAULT_VRF_BGP_GLOBALS)
    max_paths = {
        field: _get_bgp_max_paths(device, field) for field in BGP_MAX_PATHS_FIELDS
    }
    for af_name, af_attributes in DEFAULT_VRF_BGP_GLOBALS_AF.items():
        af_config = dict(af_attributes)
        if af_name in DEFAULT_VRF_MULTIPATH_AFS:
            af_config.update(max_paths)
        config["BGP_GLOBALS_AF"][f"default|{af_name}"] = af_config
    for advertise_key in DEFAULT_VRF_BGP_GLOBALS_ROUTE_ADVERTISE:
        config["BGP_GLOBALS_ROUTE_ADVERTISE"][f"default|{advertise_key}"] = {}
    # ROUTE_REDISTRIBUTE is not part of the scaffold, so it may be missing here.
    config.setdefault("ROUTE_REDISTRIBUTE", {})
    for redistribute_key in DEFAULT_VRF_ROUTE_REDISTRIBUTE:
        config["ROUTE_REDISTRIBUTE"][f"default|{redistribute_key}"] = {}

    # Set router_id of the default VRF to the primary IP address
    primary_ip = None
    if device.primary_ip4:
        primary_ip = str(device.primary_ip4.address).split("/")[0]
    elif device.primary_ip6:
        primary_ip = str(device.primary_ip6.address).split("/")[0]

    if not primary_ip:
        return

    config["BGP_GLOBALS"]["default"]["router_id"] = primary_ip

    # Calculate and add local_asn from router_id (only for IPv4)
    if device.primary_ip4:
        try:
            # Check if device is in a spine/superspine group with pre-calculated AS
            if device_as_mapping and device.id in device_as_mapping:
                local_asn = device_as_mapping[device.id]
                logger.debug(
                    f"Using group-calculated AS {local_asn} for spine/superspine device {device.name}"
                )
            else:
                # Use normal AS calculation for leaf switches and non-grouped devices
                local_asn = calculate_local_asn_from_ipv4(primary_ip)

            config["BGP_GLOBALS"]["default"]["local_asn"] = str(local_asn)
        except ValueError as e:
            logger.warning(
                f"Could not calculate local ASN for device {device.name}: {e}"
            )


def _add_vrf_configuration(config, vrf_info, netbox_interfaces):
    """Add VRF configuration to config.

    Args:
        config: Configuration dictionary to update
        vrf_info: VRF information dictionary from _get_vrf_info()
        netbox_interfaces: Dict mapping SONiC names to NetBox interface info
    """
    # Track VRFs with VNI for VXLAN configuration
    vrfs_with_vni = []

    # Add VRF definitions to config
    for vrf_name, vrf_data in vrf_info["vrfs"].items():
        if "vni" in vrf_data:
            # VRF with VNI (has RD set in NetBox)
            vni = vrf_data["vni"]
            config["VRF"][vrf_name] = {
                "fallback": "false",
                "vni": str(vni),
            }
            logger.info(f"Added VRF {vrf_name} with VNI {vni}")

            # Track for VXLAN configuration
            vrfs_with_vni.append({"vrf_name": vrf_name, "vni": vni})

            # Create VLAN with the same ID as VNI
            vlan_name = f"Vlan{vni}"
            config["VLAN"][vlan_name] = {
                "admin_status": "up",
                "autostate": "enable",
                "vlanid": str(vni),
            }
            logger.info(f"Added VLAN {vlan_name} for VRF {vrf_name}")

            # Create VLAN_INTERFACE with VRF assignment
            config["VLAN_INTERFACE"][vlan_name] = {
                "vrf_name": vrf_name,
            }
            logger.info(f"Added VLAN_INTERFACE {vlan_name} with VRF {vrf_name}")

            # Add BGP_GLOBALS_AF for this VRF
            rt_value = f"{vni}:1"

            # Add ipv4_unicast for VRF
            ipv4_af_key = f"{vrf_name}|ipv4_unicast"
            config["BGP_GLOBALS_AF"][ipv4_af_key] = {
                "ibgp_equal_cluster_length": "false",
                "max_ebgp_paths": "2",
                "max_ibgp_paths": "1",
                "route_flap_dampen": "false",
            }
            logger.info(f"Added BGP_GLOBALS_AF {ipv4_af_key}")

            # Add l2vpn_evpn for VRF with route targets
            l2vpn_af_key = f"{vrf_name}|l2vpn_evpn"
            config["BGP_GLOBALS_AF"][l2vpn_af_key] = {
                "dad-enabled": "true",
                "export-rts": [rt_value],
                "import-rts": [rt_value],
                "route-distinguisher": rt_value,
            }
            logger.info(f"Added BGP_GLOBALS_AF {l2vpn_af_key} with RT {rt_value}")

            # Add BGP_GLOBALS_ROUTE_ADVERTISE for VRF
            ipv4_adv_key = f"{vrf_name}|L2VPN_EVPN|IPV4_UNICAST"
            ipv6_adv_key = f"{vrf_name}|L2VPN_EVPN|IPV6_UNICAST"
            config["BGP_GLOBALS_ROUTE_ADVERTISE"][ipv4_adv_key] = {}
            config["BGP_GLOBALS_ROUTE_ADVERTISE"][ipv6_adv_key] = {}
            logger.info(f"Added BGP_GLOBALS_ROUTE_ADVERTISE for VRF {vrf_name}")

            # Add ROUTE_REDISTRIBUTE for VRF. The table is co-owned with the
            # orchestrator (default VRF), so create it without rebinding it.
            config.setdefault("ROUTE_REDISTRIBUTE", {})
            route_redistribute_key = f"{vrf_name}|connected|bgp|ipv4"
            config["ROUTE_REDISTRIBUTE"][route_redistribute_key] = {}
            logger.info(f"Added ROUTE_REDISTRIBUTE {route_redistribute_key}")

        elif "table_id" in vrf_data:
            # VRF with table_id (no RD set in NetBox)
            config["VRF"][vrf_name] = {"vrf_table_id": vrf_data["table_id"]}
            logger.info(f"Added VRF {vrf_name} with table ID {vrf_data['table_id']}")
        else:
            # VRF without table_id or VNI
            config["VRF"][vrf_name] = {}
            logger.info(f"Added VRF {vrf_name}")

        # Add BGP_GLOBALS for this VRF by copying from default VRF
        default_bgp = config.get("BGP_GLOBALS", {}).get("default", {})
        if default_bgp:
            config["BGP_GLOBALS"][vrf_name] = copy.deepcopy(default_bgp)
            logger.info(f"Added BGP_GLOBALS for VRF {vrf_name}")

    # Add VXLAN configuration if there are VRFs with VNI
    if vrfs_with_vni:
        # Get source IP from BGP_GLOBALS default router_id
        src_ip = config.get("BGP_GLOBALS", {}).get("default", {}).get("router_id", "")

        # Add VXLAN_TUNNEL
        config["VXLAN_TUNNEL"][VXLAN_VTEP_NAME] = {
            "dscp": "0",
            "qos-mode": "pipe",
            "src_intf": "Loopback0",
            "src_ip": src_ip,
        }
        logger.info(f"Added VXLAN_TUNNEL {VXLAN_VTEP_NAME} with src_ip {src_ip}")

        # Add VXLAN_EVPN_NVO
        config["VXLAN_EVPN_NVO"]["nvo1"] = {
            "source_vtep": VXLAN_VTEP_NAME,
        }
        logger.info(f"Added VXLAN_EVPN_NVO nvo1 with source_vtep {VXLAN_VTEP_NAME}")

        # Add VXLAN_TUNNEL_MAP for each VRF with VNI
        for vrf_entry in vrfs_with_vni:
            vni = vrf_entry["vni"]
            vlan_name = f"Vlan{vni}"
            map_key = f"{VXLAN_VTEP_NAME}|map_{vni}_{vlan_name}"
            config["VXLAN_TUNNEL_MAP"][map_key] = {
                "vlan": vlan_name,
                "vni": str(vni),
            }
            logger.info(f"Added VXLAN_TUNNEL_MAP {map_key}")

    # Add VRF assignments to interfaces
    for sonic_interface, vrf_name in vrf_info["interface_vrf_mapping"].items():
        # Check if this is a regular interface
        if sonic_interface in config.get("INTERFACE", {}):
            config["INTERFACE"][sonic_interface]["vrf_name"] = vrf_name
            logger.debug(f"Assigned interface {sonic_interface} to VRF {vrf_name}")

        # Check if this is a port channel interface
        elif sonic_interface in config.get("PORTCHANNEL_INTERFACE", {}):
            config["PORTCHANNEL_INTERFACE"][sonic_interface]["vrf_name"] = vrf_name
            logger.debug(f"Assigned port channel {sonic_interface} to VRF {vrf_name}")
        else:
            logger.debug(
                f"Interface {sonic_interface} has VRF assignment but is not in "
                f"INTERFACE or PORTCHANNEL_INTERFACE config sections"
            )


def _add_portchannel_configuration(config, portchannel_info):
    """Add port channel configuration from NetBox."""
    if portchannel_info["portchannels"]:
        for pc_name, pc_data in portchannel_info["portchannels"].items():
            # Add PORTCHANNEL configuration
            config["PORTCHANNEL"][pc_name] = {
                "admin_status": pc_data["admin_status"],
                "fast_rate": pc_data["fast_rate"],
                "min_links": pc_data["min_links"],
                "mtu": pc_data["mtu"],
            }

            # Add PORTCHANNEL_INTERFACE configuration to enable IPv6 link-local
            config["PORTCHANNEL_INTERFACE"][pc_name] = {
                "ipv6_use_link_local_only": "enable"
            }

            # Add PORTCHANNEL_MEMBER configuration for each member
            for member in pc_data["members"]:
                member_key = f"{pc_name}|{member}"
                config["PORTCHANNEL_MEMBER"][member_key] = {}

            logger.debug(
                f"Added port channel {pc_name} with {len(pc_data['members'])} members"
            )


def _add_log_server_configuration(config, device):
    """Add SYSLOG_SERVER configuration to device config.

    The configuration is taken from multiple _segment_log_server_* variables
    in the config_context of the device.
    """
    hosts = device.config_context.get("_segment_log_server_hosts", [])
    if hosts:
        proto = device.config_context.get("_segment_log_server_proto", "udp")
        severity = device.config_context.get("_segment_log_server_severity", "info")
        vrf = device.config_context.get("_segment_log_server_vrf", "mgmt")
        config["SYSLOG_SERVER"] = {}
        for host in hosts:
            config["SYSLOG_SERVER"][host] = {}
            config["SYSLOG_SERVER"][host]["message-type"] = "log"
            config["SYSLOG_SERVER"][host]["protocol"] = proto.upper()
            config["SYSLOG_SERVER"][host]["remote-port"] = "514"
            config["SYSLOG_SERVER"][host]["severity"] = severity
            config["SYSLOG_SERVER"][host]["vrf_name"] = vrf

            logger.debug(f"Added syslog_server {host}")


def _add_snmp_configuration(config, device, oob_ip):
    """Add Snmp configuration to device config.

    The configuration is taken from multiple _segment_snmp_server_* variables
    in the config_context of the device.
    """

    # Decrypt the secrets Custom Field. The vault needs the key file and
    # Redis, and get_vault() logs ERRORs where those are absent, so it is
    # only built when there are secrets to decrypt.
    node_secrets = device.custom_fields.get("secrets", {})
    if node_secrets is None:
        node_secrets = {}
    if node_secrets:
        deep_decrypt(node_secrets, get_vault())

    # Configure SNMP location and contact
    location = device.config_context.get("_segment_snmp_server_location", "Data Center")
    contact = device.config_context.get(
        "_segment_snmp_server_contact", "info@example.com"
    )
    config["SNMP_SERVER"] = {"SYSTEM": {"sysContact": contact, "sysLocation": location}}

    # Configure SNMP traps
    traps = device.config_context.get("_segment_snmp_server_traps", True)
    if traps:
        config["SNMP_SERVER"]["SYSTEM"]["traps"] = "enable"

    if oob_ip:
        config["SNMP_AGENT_ADDRESS_CONFIG"] = {
            f"{oob_ip}|161|mgmt": {"name": "agentEntry1"}
        }

    # Configure SNMP user
    username = device.config_context.get("_segment_snmp_server_username", None)
    if username:
        userauthpass = node_secrets.get(
            "_segment_snmp_server_userauthpass", "OBFUSCATEDAUTHSECRET"
        )
        userprivpass = node_secrets.get(
            "_segment_snmp_server_userprivpass", "OBFUSCATEDPRIVSECRET"
        )
        config["SNMP_SERVER_GROUP_MEMBER"] = {}
        config["SNMP_SERVER_USER"] = {}
        config["SNMP_SERVER_GROUP_MEMBER"][f"monitoring|{username}"] = {
            "securityModel": ["usm"]
        }
        config["SNMP_SERVER_USER"][f"{username}"] = {
            "shaKey": userauthpass,
            "aesKey": userprivpass,
        }
        logger.debug(f"Added snmp_server_user {username}")

        hosts = device.config_context.get("_segment_snmp_server_hosts", [])
        if hosts:
            config["SNMP_SERVER_PARAMS"] = {}
            config["SNMP_SERVER_TARGET"] = {}
            counter = 1
            for host in hosts:
                config["SNMP_SERVER_PARAMS"][f"targetEntry{counter}"] = {
                    "security-level": "auth-priv",
                    "user": username,
                }
                config["SNMP_SERVER_TARGET"][f"targetEntry{counter}"] = {
                    "ip": host,
                    "port": "162",
                    "retries": "3",
                    "tag": ["trapNotify", "mgmt"],
                    "targetParams": f"targetEntry{counter}",
                    "timeout": "1500",
                }
                counter += 1

                logger.debug(f"Added snmp_server_target {host}")


def _get_gnmi_port(config):
    """Return the gNMI server port for the GNMI_ONLY control-plane ACL rule.

    The telemetry/gNMI container reads its listen port from
    TELEMETRY|gnmi|port and falls back to 8080 when unset, so the ACL rule
    follows the same lookup against the (read-only) TELEMETRY table,
    treating a present-but-empty value (null, "") as unset like the
    container does. A malformed value (non-numeric or outside 1-65535)
    also falls back to the default, with a warning, rather than
    propagating: the rule must always carry a bindable L4_DST_PORT --
    caclmgrd otherwise skips the whole EXTERNAL_CLIENT table and gNMI
    would silently stay unrestricted -- and the container cannot bind such
    a value either, so the substituted default cannot mismatch a live gNMI
    listener.
    """
    port = config.get("TELEMETRY", {}).get("gnmi", {}).get("port")
    if port is None or str(port).strip() == "":
        return DEFAULT_GNMI_PORT
    try:
        port_number = int(str(port).strip())
    except ValueError:
        port_number = -1
    if not 1 <= port_number <= 65535:
        logger.warning(
            f"TELEMETRY|gnmi|port value {port!r} is not a usable TCP port; "
            f"using default {DEFAULT_GNMI_PORT} for the GNMI_ONLY ACL rule"
        )
        return DEFAULT_GNMI_PORT
    return str(port_number)


def _add_ctrlplane_acls(config, oob_ip, prefix_len):
    """Add control-plane ACLs restricting SSH, SNMP and gNMI to the OOB network.

    Emits ACL_TABLE entries of type CTRLPLANE bound to the SSH, SNMP and
    EXTERNAL_CLIENT (gNMI/telemetry) caclmgrd services, plus one ACL_RULE
    per table accepting only the device's OOB management subnet (the
    network-normalised oob_ip/prefix_len). caclmgrd installs an implicit
    default-drop for every service bound in a CTRLPLANE table, so sources
    outside the OOB subnet -- e.g. front-panel interfaces with IPs in the
    default VRF -- can no longer reach SSH, SNMP or gNMI.

    caclmgrd's EXTERNAL_CLIENT service has no built-in destination port
    (verified against sonic-host-services 202211 through master): the rule
    must carry it in L4_DST_PORT, otherwise caclmgrd skips the whole table
    and the gNMI restriction would silently not exist.

    ACL_TABLE and ACL_RULE are generator-owned (ON_DEMAND_OWNED_TABLE_KEYS),
    so they are rebuilt from scratch on every regen and stay absent when the
    device has no OOB IP. They are also multi-owner
    (MULTI_OWNER_OWNED_TABLE_KEYS): this helper merges only its own SSH_ONLY /
    SNMP_ONLY / GNMI_ONLY keys per key rather than rebinding the table
    wholesale -- the central owned-table drop in generate_sonic_config clears
    stale entries up front, and per-key merge lets coexisting control-plane
    helpers compose. The rules are IPv4 (SRC_IP); a non-IPv4 OOB IP logs a
    warning and emits nothing rather than failing the whole config generation.
    """
    network = ipaddress.ip_network(f"{oob_ip}/{prefix_len}", strict=False)
    if network.version != 4:
        logger.warning(
            f"OOB IP {oob_ip}/{prefix_len} is not IPv4; skipping control-plane ACLs"
        )
        return

    accept_from_oob = {
        "PRIORITY": "9999",
        "PACKET_ACTION": "ACCEPT",
        "SRC_IP": str(network),
        "IP_TYPE": "IP",
    }
    config.setdefault("ACL_TABLE", {})
    config["ACL_TABLE"]["SSH_ONLY"] = {
        "policy_desc": "SSH_ONLY",
        "type": "CTRLPLANE",
        "services": ["SSH"],
    }
    config["ACL_TABLE"]["SNMP_ONLY"] = {
        "policy_desc": "SNMP_ONLY",
        "type": "CTRLPLANE",
        "services": ["SNMP"],
    }
    config["ACL_TABLE"]["GNMI_ONLY"] = {
        "policy_desc": "GNMI_ONLY",
        "type": "CTRLPLANE",
        "services": ["EXTERNAL_CLIENT"],
    }
    config.setdefault("ACL_RULE", {})
    config["ACL_RULE"]["SSH_ONLY|RULE_1"] = dict(accept_from_oob)
    config["ACL_RULE"]["SNMP_ONLY|RULE_1"] = dict(accept_from_oob)
    config["ACL_RULE"]["GNMI_ONLY|RULE_1"] = {
        **accept_from_oob,
        "L4_DST_PORT": _get_gnmi_port(config),
    }
