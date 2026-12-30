# SPDX-License-Identifier: Apache-2.0

import configparser
from datetime import datetime, timezone
import fnmatch
import json
import subprocess

from cliff.command import Command
from loguru import logger
from tabulate import tabulate

from osism import settings, utils
from osism.commands.console import resolve_host_with_fallback
from osism.utils.hardware import cabling, parse_linux, parse_sonic
from osism.utils.hardware.collect import (
    Request,
    add_collection_arguments,
    collect,
    dump_raw,
)
from osism.utils.hardware.mapping import (
    fetch_devices,
    fetch_interfaces,
    find_devices,
    map_node_ports,
    map_switch_ports,
    physical_interfaces,
    sonic_alias_index,
    sonic_name_index,
)
from osism.utils.hardware.parse_lldp import (
    LldpError,
    linux_neighbours,
    sonic_neighbours,
    sonic_unread_ports,
)
from osism.utils.hardware.parse_packages import PackagesError, parse_packages
from osism.utils.hardware.render import (
    FORMATS,
    Column,
    Metric,
    RenderError,
    add_output_arguments,
    flatten,
    output_columns,
    render_csv,
    render_json,
    render_prometheus,
    render_table,
    select_columns,
    sort_rows,
    write_output,
)
from osism.utils.hardware.selection import (
    KIND_NODE,
    KIND_SWITCH,
    SelectionError,
    add_selection_arguments,
    resolve_addresses,
    select_play_targets,
    select_targets,
)
from osism.utils.inventory import get_hosts_from_inventory, get_inventory_path
from osism.utils.ssh import ensure_known_hosts_file, KNOWN_HOSTS_PATH


class Memory(Command):
    def get_parser(self, prog_name):
        parser = super(Memory, self).get_parser(prog_name)
        parser.add_argument(
            "-l",
            "--limit",
            type=str,
            help="Limit selected hosts to an additional pattern",
        )
        return parser

    def take_action(self, parsed_args):
        if not ensure_known_hosts_file():
            logger.warning(
                f"Could not initialize {KNOWN_HOSTS_PATH}, SSH may show warnings"
            )

        try:
            command = [
                "ansible-inventory",
                "-i",
                get_inventory_path("/ansible/inventory/hosts.yml"),
                "--list",
            ]
            if parsed_args.limit:
                command.extend(["--limit", parsed_args.limit])

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                logger.error("Error loading inventory.")
                return 1
        except subprocess.TimeoutExpired:
            logger.error("Timeout loading inventory.")
            return 1

        data = json.loads(result.stdout)
        hosts = get_hosts_from_inventory(data)

        if not hosts:
            logger.error("No hosts found in inventory.")
            return

        ssh_base = [
            "/usr/bin/ssh",
            "-i",
            "/ansible/secrets/id_rsa.operator",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "LogLevel=ERROR",
            "-o",
            f"UserKnownHostsFile={KNOWN_HOSTS_PATH}",
            "-o",
            "ConnectTimeout=10",
        ]
        dmidecode_command = (
            "sudo dmidecode -t memory | grep 'Size:' | grep -v 'No Module'"
            " | awk '{if($3==\"MB\") s+=$2/1024; else s+=$2} END {print s}'"
        )
        uuid_command = "sudo cat /sys/class/dmi/id/product_uuid"

        table = []
        total_memory_gb = 0
        failed_hosts = []

        for host in hosts:
            resolved_host = resolve_host_with_fallback(host)

            try:
                memory_result = subprocess.run(
                    [
                        *ssh_base,
                        f"{settings.OPERATOR_USER}@{resolved_host}",
                        dmidecode_command,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

                if memory_result.returncode != 0:
                    logger.warning(
                        f"Failed to get memory info from {host}: {memory_result.stderr.strip()}"
                    )
                    failed_hosts.append(host)
                    continue

                uuid_result = subprocess.run(
                    [
                        *ssh_base,
                        f"{settings.OPERATOR_USER}@{resolved_host}",
                        uuid_command,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

                product_uuid = (
                    uuid_result.stdout.strip() if uuid_result.returncode == 0 else "n/a"
                )
                memory_gb = int(memory_result.stdout.strip())
                total_memory_gb += memory_gb
                table.append([host, product_uuid, memory_gb])

            except subprocess.TimeoutExpired:
                logger.warning(f"Timeout connecting to {host}.")
                failed_hosts.append(host)
            except (ValueError, AttributeError):
                logger.warning(f"Could not parse memory info from {host}.")
                failed_hosts.append(host)

        if table:
            print(
                tabulate(
                    table,
                    headers=["Host", "UUID", "Memory (GB)"],
                    tablefmt="psql",
                )
            )
            print()
            print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"Hosts: {len(table)}")
            print(f"Memory: {total_memory_gb} GB")

        if failed_hosts:
            print()
            logger.warning(
                f"Failed to query {len(failed_hosts)} host(s): {', '.join(failed_hosts)}"
            )


class Bgp(Command):
    def get_parser(self, prog_name):
        parser = super(Bgp, self).get_parser(prog_name)
        parser.add_argument(
            "-l",
            "--limit",
            type=str,
            help="Limit selected hosts to an additional pattern",
        )
        parser.add_argument(
            "--afi",
            type=str,
            nargs="+",
            choices=[
                "ipv4Unicast",
                "ipv4Multicast",
                "ipv4Vpn",
                "ipv4Flowspec",
                "ipv6Unicast",
                "ipv6Multicast",
                "ipv6Vpn",
                "ipv6Flowspec",
                "l2VpnEvpn",
            ],
            help="Filter by address family (e.g. ipv4Unicast ipv6Unicast)",
        )
        return parser

    def take_action(self, parsed_args):
        if not ensure_known_hosts_file():
            logger.warning(
                f"Could not initialize {KNOWN_HOSTS_PATH}, SSH may show warnings"
            )

        try:
            command = [
                "ansible-inventory",
                "-i",
                get_inventory_path("/ansible/inventory/hosts.yml"),
                "--list",
            ]
            if parsed_args.limit:
                command.extend(["--limit", parsed_args.limit])

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                logger.error("Error loading inventory.")
                return 1
        except subprocess.TimeoutExpired:
            logger.error("Timeout loading inventory.")
            return 1

        data = json.loads(result.stdout)
        hosts = get_hosts_from_inventory(data)

        if not hosts:
            logger.error("No hosts found in inventory.")
            return

        ssh_base = [
            "/usr/bin/ssh",
            "-i",
            "/ansible/secrets/id_rsa.operator",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "LogLevel=ERROR",
            "-o",
            f"UserKnownHostsFile={KNOWN_HOSTS_PATH}",
            "-o",
            "ConnectTimeout=10",
        ]
        bgp_command = 'sudo vtysh -c "show bgp summary json"'

        table = []
        failed_hosts = []

        for host in hosts:
            resolved_host = resolve_host_with_fallback(host)

            try:
                bgp_result = subprocess.run(
                    [
                        *ssh_base,
                        f"{settings.OPERATOR_USER}@{resolved_host}",
                        bgp_command,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

                if bgp_result.returncode != 0:
                    logger.warning(
                        f"Failed to get BGP info from {host}: {bgp_result.stderr.strip()}"
                    )
                    failed_hosts.append(host)
                    continue

                bgp_data = json.loads(bgp_result.stdout)

                afi_filter = None
                if parsed_args.afi:
                    afi_filter = {a.lower() for a in parsed_args.afi}

                for afi, afi_data in bgp_data.items():
                    if afi_filter is not None and afi.lower() not in afi_filter:
                        continue
                    peers = afi_data.get("peers", {})
                    for peer_name, peer_data in peers.items():
                        table.append(
                            [
                                host,
                                afi,
                                peer_name,
                                peer_data.get("hostname", "n/a"),
                                peer_data.get("remoteAs", "n/a"),
                                peer_data.get("localAs", "n/a"),
                                peer_data.get("state", "n/a"),
                                peer_data.get("peerState", "n/a"),
                                peer_data.get("peerUptime", "n/a"),
                                peer_data.get("msgRcvd", 0),
                                peer_data.get("msgSent", 0),
                                peer_data.get("pfxRcd", 0),
                                peer_data.get("pfxSnt", 0),
                                peer_data.get("connectionsEstablished", 0),
                                peer_data.get("connectionsDropped", 0),
                            ]
                        )

            except subprocess.TimeoutExpired:
                logger.warning(f"Timeout connecting to {host}.")
                failed_hosts.append(host)
            except (ValueError, json.JSONDecodeError):
                logger.warning(f"Could not parse BGP info from {host}.")
                failed_hosts.append(host)

        if table:
            print(
                tabulate(
                    table,
                    headers=[
                        "Host",
                        "AFI",
                        "Peer",
                        "Remote Hostname",
                        "Remote AS",
                        "Local AS",
                        "State",
                        "Peer State",
                        "Uptime",
                        "Msg Rcvd",
                        "Msg Sent",
                        "Pfx Rcvd",
                        "Pfx Sent",
                        "Conn Est",
                        "Conn Drop",
                    ],
                    tablefmt="psql",
                )
            )
            print()
            print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"Hosts: {len(set(row[0] for row in table))}")
            print(f"Sessions: {len(table)}")
            established = sum(1 for row in table if row[6] == "Established")
            print(f"Established: {established}/{len(table)}")

        if failed_hosts:
            print()
            logger.warning(
                f"Failed to query {len(failed_hosts)} host(s): {', '.join(failed_hosts)}"
            )


class Status(Command):
    def get_parser(self, prog_name):
        parser = super(Status, self).get_parser(prog_name)
        parser.add_argument(
            "type",
            type=str,
            choices=["bootstrap"],
            help="Type of status to report",
        )
        parser.add_argument(
            "-l",
            "--limit",
            type=str,
            help="Limit selected hosts to an additional pattern",
        )
        parser.add_argument(
            "--status",
            type=str,
            choices=["True", "False"],
            default=None,
            help="Filter by status value",
        )
        return parser

    def take_action(self, parsed_args):
        if not ensure_known_hosts_file():
            logger.warning(
                f"Could not initialize {KNOWN_HOSTS_PATH}, SSH may show warnings"
            )

        try:
            command = [
                "ansible-inventory",
                "-i",
                get_inventory_path("/ansible/inventory/hosts.yml"),
                "--list",
            ]
            if parsed_args.limit:
                command.extend(["--limit", parsed_args.limit])

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                logger.error("Error loading inventory.")
                return 1
        except subprocess.TimeoutExpired:
            logger.error("Timeout loading inventory.")
            return 1

        data = json.loads(result.stdout)
        hosts = get_hosts_from_inventory(data)

        if not hosts:
            logger.error("No hosts found in inventory.")
            return

        ssh_base = [
            "/usr/bin/ssh",
            "-i",
            "/ansible/secrets/id_rsa.operator",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "LogLevel=ERROR",
            "-o",
            f"UserKnownHostsFile={KNOWN_HOSTS_PATH}",
            "-o",
            "ConnectTimeout=10",
        ]
        fact_command = "cat /etc/ansible/facts.d/osism.fact"

        section = parsed_args.type

        filter_status = parsed_args.status

        table = []
        failed_hosts = []

        for host in hosts:
            resolved_host = resolve_host_with_fallback(host)

            try:
                fact_result = subprocess.run(
                    [
                        *ssh_base,
                        f"{settings.OPERATOR_USER}@{resolved_host}",
                        fact_command,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

                if fact_result.returncode != 0:
                    status = "False"
                    timestamp = "n/a"
                else:
                    config = configparser.ConfigParser()
                    config.read_string(fact_result.stdout)

                    status = config.get(section, "status", fallback="False")
                    timestamp = config.get(section, "timestamp", fallback="n/a")

                if filter_status and status != filter_status:
                    continue

                table.append([host, status, timestamp])

            except subprocess.TimeoutExpired:
                logger.warning(f"Timeout connecting to {host}.")
                failed_hosts.append(host)
            except (ValueError, configparser.Error):
                logger.warning(f"Could not parse {section} info from {host}.")
                failed_hosts.append(host)

        if table:
            print(
                tabulate(
                    table,
                    headers=["Host", "Status", "Timestamp"],
                    tablefmt="psql",
                )
            )
            print()
            print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"Hosts: {len(table)}")

        if failed_hosts:
            print()
            logger.warning(
                f"Failed to query {len(failed_hosts)} host(s): {', '.join(failed_hosts)}"
            )


def _collect_hardware(parsed_args, requests, skipped=None, targets=None):
    """Select the devices of a hardware report and query them.

    Args:
        skipped: When given, collects the inventory hosts the selection had
            to leave out, see ``select_targets``
        targets: Devices to query, instead of those the selection options
            of ``add_selection_arguments`` select

    Returns:
        ``(targets, collection)``

    Raises:
        SelectionError: The selection failed or matched no device
    """
    if not ensure_known_hosts_file():
        logger.warning(
            f"Could not initialize {KNOWN_HOSTS_PATH}, SSH may show warnings"
        )

    if targets is None:
        targets = select_targets(parsed_args, utils.nb, skipped)
    resolve_addresses(targets, resolve_host_with_fallback)

    collection = collect(
        targets,
        requests,
        parallel=parsed_args.parallel,
        timeout=parsed_args.timeout,
    )
    if parsed_args.dump_raw:
        paths = dump_raw(collection, parsed_args.dump_raw)
        logger.info(f"Wrote {len(paths)} raw document(s) to {parsed_args.dump_raw}")

    return targets, collection


def _fetch_netbox_interfaces(targets):
    """Return the NetBox interfaces per device ID, empty without NetBox."""
    device_ids = [target.device_id for target in targets if target.device_id]
    if not utils.nb or not device_ids:
        return {}
    try:
        return fetch_interfaces(utils.nb, device_ids)
    except Exception as exc:
        logger.warning(f"Could not load interfaces from NetBox: {exc}")
        return {}


def _warn_failed(failed):
    if failed:
        details = ", ".join(f"{item['name']} ({item['error']})" for item in failed)
        logger.warning(f"Failed to query {len(failed)} device(s): {details}")


def _matches_interface(patterns, *names):
    if not patterns:
        return True
    return any(
        fnmatch.fnmatchcase(name, pattern)
        for pattern in patterns
        for name in names
        if name
    )


TRANSCEIVER_COLUMNS = [
    Column("device_name", "Device"),
    Column("device_inventory_hostname", "Inventory Hostname", default=False),
    Column("device_kind", "Kind", default=False),
    Column("device_address", "Address", default=False),
    Column("device_site", "Site", default=False),
    Column("device_rack", "Rack", default=False),
    Column("device_role", "Role", default=False),
    Column("device_device_type", "Device Type", default=False),
    Column("device_manufacturer", "Manufacturer", default=False),
    Column("device_serial", "Device Serial", default=False),
    Column("device_system_vendor", "System Vendor", default=False),
    Column("device_system_model", "System Model", default=False),
    Column("device_hwsku", "HWSKU", default=False),
    Column("device_platform", "Platform", default=False),
    Column("device_asic", "ASIC", default=False),
    Column("device_os_version", "OS Version", default=False),
    Column("device_firmware_bios", "BIOS", default=False),
    Column("device_firmware_cpld", "CPLD", default=False),
    Column("device_firmware_onie", "ONIE", default=False),
    Column("interface_name", "Interface"),
    Column("interface_kind", "Port Kind", default=False),
    Column("interface_parent", "Parent", default=False),
    Column("interface_alias", "Alias", default=False),
    Column("interface_netbox_name", "NetBox Interface"),
    Column("interface_mapping", "Mapping"),
    Column("interface_netbox_peer_device", "NetBox Peer Device", default=False),
    Column("interface_netbox_peer_interface", "NetBox Peer Interface", default=False),
    Column("interface_lldp_neighbor", "LLDP Neighbor", default=False),
    Column("interface_lldp_neighbor_port", "LLDP Neighbor Port", default=False),
    Column("interface_admin_status", "Admin"),
    Column("interface_oper_status", "Oper"),
    Column("interface_speed", "Speed"),
    Column("interface_duplex", "Duplex", default=False),
    Column("interface_autoneg", "Autoneg", default=False),
    Column("interface_fec", "FEC", default=False),
    Column("interface_mtu", "MTU", default=False),
    Column("interface_mac", "MAC", default=False),
    Column("interface_permanent_mac", "Permanent MAC", default=False),
    Column("interface_port_type", "Port Type", default=False),
    Column("interface_bond", "Bond", default=False),
    Column("nic_pci_address", "PCI Address", default=False),
    Column("nic_vendor", "NIC Vendor", default=False),
    Column("nic_model", "NIC Model"),
    Column("nic_subsystem_vendor", "NIC Subsystem Vendor", default=False),
    Column("nic_subsystem_model", "NIC Subsystem Model", default=False),
    Column("nic_revision", "NIC Revision", default=False),
    Column("nic_serial", "NIC Serial", default=False),
    Column("nic_driver", "Driver", default=False),
    Column("nic_driver_version", "Driver Version", default=False),
    Column("nic_firmware_version", "NIC Firmware"),
    Column("transceiver_present", "Present", default=False),
    Column("transceiver_error", "Module Error", default=False),
    Column("transceiver_form_factor", "Form Factor"),
    Column("transceiver_connector", "Connector", default=False),
    Column("transceiver_vendor", "Vendor"),
    Column("transceiver_vendor_oui", "Vendor OUI", default=False),
    Column("transceiver_part_number", "Part Number"),
    Column("transceiver_serial", "Serial"),
    Column("transceiver_revision", "Revision"),
    Column("transceiver_date_code", "Date Code", default=False),
    Column("transceiver_firmware_active", "Firmware"),
    Column("transceiver_firmware_inactive", "Inactive Firmware", default=False),
    Column("transceiver_compliance", "Compliance", default=False),
    Column("transceiver_cable_length", "Cable Length", default=False),
    Column("transceiver_wavelength", "Wavelength", default=False),
    Column("transceiver_dom_temperature", "Temperature", default=False),
    Column("transceiver_dom_voltage", "Voltage", default=False),
    Column("transceiver_dom_lanes", "Lanes", default=False),
]

# Fields of an interface entry, in the order they appear in JSON
TRANSCEIVER_INTERFACE_FIELDS = [
    "name",
    "kind",
    "parent",
    "alias",
    "netbox_name",
    "mapping",
    "netbox_peer_device",
    "netbox_peer_interface",
    "lldp_neighbor",
    "lldp_neighbor_port",
    "admin_status",
    "oper_status",
    "speed",
    "duplex",
    "autoneg",
    "fec",
    "mtu",
    "mac",
    "permanent_mac",
    "port_type",
    "bond",
]


def _serial_text(documented, reported):
    """Return the serial number of a device as shown in a table or CSV.

    Args:
        documented: Serial number in NetBox
        reported: Serial number the device reports

    Returns:
        One value when both agree or only one is known, both otherwise:
        ``ABC123 (device: To Be Filled By O.E.M.)``
    """
    if not documented or not reported or documented == reported:
        return documented or reported
    return f"{documented} (device: {reported})"


def _warn_unknown_presence(devices):
    """Log the ports whose module presence is unknown, and count them."""
    count = 0
    for device in devices:
        reasons = {}
        for interface in device["interfaces"]:
            error = interface["transceiver"].get("error")
            if error:
                reasons.setdefault(error, []).append(interface["name"])
        for error, names in reasons.items():
            count += len(names)
            logger.warning(
                f"{device['name']}: module presence unknown on {len(names)} "
                f"port(s) ({error}): {', '.join(names)}"
            )
    return count


def _transceiver_device(target, document, netbox_interfaces, dom):
    """Build the report entry of one device from its collector document.

    Args:
        target: The device
        document: Raw document of the collector
        netbox_interfaces: All NetBox interfaces of the device
        dom: Include the diagnostic readings of the modules
    """
    # Management, virtual and LAG interfaces have no port with a cage
    documented = physical_interfaces(netbox_interfaces, include_mgmt=False)
    neighbours = {}

    if target.kind == KIND_SWITCH:
        system, ports = parse_sonic.parse_inventory(document, dom)
        index = sonic_name_index(target.hwsku or system.get("hwsku"), netbox_interfaces)
        matches, unmatched = map_switch_ports(ports, documented, index)
    else:
        system, ports = parse_linux.parse_inventory(document, dom)
        try:
            neighbours = linux_neighbours(document)
        except LldpError as exc:
            # LLDP is a bonus in this report, a node without lldpd is fine
            logger.debug(f"{target.name}: no LLDP data: {exc}")
        matches, unmatched = map_node_ports(ports, documented, neighbours)

    interfaces = []
    for port in ports:
        match = matches[port["name"]]
        port["mapping"] = match.method
        if match.interface is not None:
            port["netbox_name"] = match.interface.name
            endpoints = match.interface.endpoints
            port["netbox_peer_device"] = (
                ", ".join(endpoint.device for endpoint in endpoints) or None
            )
            port["netbox_peer_interface"] = (
                ", ".join(endpoint.interface for endpoint in endpoints) or None
            )
        seen = neighbours.get(port["name"]) or []
        if seen:
            port["lldp_neighbor"] = seen[0]["system_name"] or seen[0]["chassis_id"]
            port["lldp_neighbor_port"] = seen[0]["port_id"]

        entry = {field: port.get(field) for field in TRANSCEIVER_INTERFACE_FIELDS}
        entry["nic"] = port.get("nic")
        entry["transceiver"] = port["transceiver"]
        interfaces.append(entry)

    device = target.describe()
    # Both serial numbers are kept: what the device reports can be a filler
    # such as "To Be Filled By O.E.M." on whitebox boards
    device["system_serial"] = system.get("serial")
    device["system_vendor"] = system.get("system_vendor")
    device["system_model"] = system.get("system_model")
    if target.kind == KIND_SWITCH:
        for field in ("hwsku", "platform", "asic", "os_version", "firmware"):
            device[field] = system.get(field)
    device["interfaces"] = interfaces
    device["unmatched_netbox_interfaces"] = [interface.name for interface in unmatched]
    return device


class Transceiver(Command):
    """Report transceivers and NIC hardware of nodes and SONiC switches."""

    def get_parser(self, prog_name):
        parser = super(Transceiver, self).get_parser(prog_name)
        add_selection_arguments(parser)
        parser.add_argument(
            "--include-vf",
            action="store_true",
            help="Also report SR-IOV virtual functions",
        )
        parser.add_argument(
            "--include-infiniband",
            action="store_true",
            help="Also report InfiniBand ports",
        )
        parser.add_argument(
            "--interface",
            action="append",
            metavar="PATTERN",
            help="Only show ports whose name on the device or in NetBox matches the pattern (can be used multiple times)",
        )
        parser.add_argument(
            "--present",
            action="store_true",
            help="Only show ports with a module plugged in",
        )
        parser.add_argument(
            "--oper-status",
            choices=["up", "down"],
            help="Only show ports with this link state",
        )
        add_output_arguments(parser)
        parser.add_argument(
            "--dom",
            action="store_true",
            help="Include the diagnostic readings of the modules (temperature, voltage, optical power)",
        )
        add_collection_arguments(parser)
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit with 1 when a device could not be queried or the module presence of a port is unknown",
        )
        return parser

    def take_action(self, parsed_args):
        try:
            columns = output_columns(TRANSCEIVER_COLUMNS, parsed_args)
        except RenderError as exc:
            logger.error(str(exc))
            return 1

        node_options = []
        if parsed_args.include_vf:
            node_options.append("--include-vf")
        if parsed_args.include_infiniband:
            node_options.append("--include-infiniband")
        switch_sections = ["ports", "transceiver", "system"]
        if parsed_args.dom:
            switch_sections.append("dom")
        requests = {
            # Reading the module EEPROM needs root
            KIND_NODE: Request(
                sections=["ports", "lldp", "ethtool", "module", "nic", "system"],
                options=node_options,
                sudo=True,
            ),
            KIND_SWITCH: Request(sections=switch_sections),
        }

        try:
            targets, collection = _collect_hardware(parsed_args, requests)
        except SelectionError as exc:
            logger.error(str(exc))
            return 1

        netbox_interfaces = _fetch_netbox_interfaces(targets)
        failed = list(collection.failed)
        devices = []
        for target in targets:
            document = collection.documents.get(target.key)
            if document is None:
                continue
            try:
                devices.append(
                    _transceiver_device(
                        target,
                        document,
                        netbox_interfaces.get(target.device_id) or [],
                        parsed_args.dom,
                    )
                )
            except Exception as exc:
                failed.append(
                    {
                        "name": target.name,
                        "device_id": target.device_id,
                        "error": f"unparsable output: {type(exc).__name__}: {exc}",
                    }
                )

        # Counted before the row filters, which only change what is shown
        unknown = _warn_unknown_presence(devices)

        for device in devices:
            device["interfaces"] = [
                interface
                for interface in device["interfaces"]
                if _matches_interface(
                    parsed_args.interface, interface["name"], interface["netbox_name"]
                )
                and (not parsed_args.present or interface["transceiver"]["present"])
                and (
                    not parsed_args.oper_status
                    or interface["oper_status"] == parsed_args.oper_status
                )
            ]

        if parsed_args.format == "json":
            document = {
                "generated_at": datetime.now(timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "devices": devices,
                "failed": failed,
            }
            try:
                text = render_json(document)
            except RenderError as exc:
                logger.error(str(exc))
                return 1
            write_output(text, parsed_args.output)
        else:
            rows = []
            for device in devices:
                attributes = {
                    key: value
                    for key, value in device.items()
                    if key not in ("interfaces", "unmatched_netbox_interfaces")
                }
                # One column for both serial numbers
                attributes["serial"] = _serial_text(
                    attributes.pop("serial"), attributes.pop("system_serial")
                )
                for interface in device["interfaces"]:
                    port = {
                        key: value
                        for key, value in interface.items()
                        if key not in ("nic", "transceiver")
                    }
                    rows.append(
                        flatten(
                            {
                                "device": attributes,
                                "interface": port,
                                "nic": interface["nic"] or {},
                                "transceiver": interface["transceiver"],
                            }
                        )
                    )
            rows = sort_rows(rows, "device_name", "interface_name")

            # Written even when nothing matched, so that no earlier report
            # at the --output path is mistaken for the current one
            if parsed_args.format == "csv":
                write_output(render_csv(rows, columns), parsed_args.output)
            else:
                # Ports, not modules: the ports of a breakout cable share one
                present = sum(1 for row in rows if row.get("transceiver_present"))
                footer = [
                    f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                    f"Devices: {len(devices)}",
                    f"Ports: {len(rows)}",
                    f"Ports with modules: {present}",
                ]
                write_output(render_table(rows, columns, footer), parsed_args.output)

            for device in devices:
                unmatched = device["unmatched_netbox_interfaces"]
                if unmatched:
                    logger.warning(
                        f"{device['name']}: {len(unmatched)} NetBox interface(s) "
                        f"without a live port: {', '.join(unmatched)}"
                    )

        _warn_failed(failed)
        if parsed_args.strict and (failed or unknown):
            return 1


LLDP_COMPARE_COLUMNS = [
    Column("device", "Device"),
    Column("interface", "Interface"),
    Column("netbox_interface", "NetBox Interface", default=False),
    Column("mapping", "Mapping", default=False),
    Column("oper_status", "Link", default=False),
    Column("expected", "Expected"),
    Column("seen", "Seen"),
    Column("result", "Result"),
    Column("hint", "Hint"),
    Column("remote_system", "Remote Switch", default=False),
    Column("remote_port", "Remote Port", default=False),
    Column("port_description", "Port Description", default=False),
    Column("chassis_id", "Chassis ID", default=False),
    Column("management_addresses", "Management Address", default=False),
    Column("age", "Age", default=False),
]

# Without the comparison the report is the neighbour listing it used to be,
# with the two checks that need no NetBox data appended.
LLDP_LISTING_COLUMNS = [
    Column("device", "Host"),
    Column("interface", "Local Interface"),
    Column("remote_system", "Remote Switch"),
    Column("remote_port", "Remote Port"),
    Column("port_description", "Port Description"),
    Column("age", "Age"),
    Column("result", "Result"),
    Column("hint", "Hint"),
    Column("oper_status", "Link", default=False),
    Column("chassis_id", "Chassis ID", default=False),
    Column("management_addresses", "Management Address", default=False),
]


def _lldp_device(target, document, netbox_interfaces, compare, no_mgmt):
    """Build the live view of one device from its collector document.

    Raises:
        LldpError: The device has no usable LLDP data
    """
    unchecked = {}
    if target.kind == KIND_SWITCH:
        ports = parse_sonic.parse_ports(document)
        neighbours = sonic_neighbours(document)
        mgmt_port = parse_sonic.parse_mgmt_port(document)
        if no_mgmt:
            neighbours.pop(parse_sonic.MGMT_PORT, None)
        elif mgmt_port is not None:
            ports.append(mgmt_port)
            unchecked = sonic_unread_ports(document)
    else:
        ports = parse_linux.parse_ports(document)
        neighbours = linux_neighbours(document)

    device = cabling.LiveDevice(
        name=target.name,
        kind=target.kind,
        hostname=target.hostname,
        device_id=target.device_id,
        ports=ports,
        neighbours=neighbours,
        unchecked=unchecked,
    )
    if not compare:
        return device

    # LLDP runs on the member ports, and NetBox cables are attached to them.
    # Management interfaces take part in the mapping also with --no-mgmt,
    # so that a live port documented as one is recognised and left out.
    documented = physical_interfaces(netbox_interfaces)
    if target.kind == KIND_SWITCH:
        hwsku = target.hwsku or parse_sonic.device_metadata(document).get("hwsku")
        index = sonic_name_index(hwsku, netbox_interfaces)
        device.matches, device.unmatched = map_switch_ports(ports, documented, index)
    else:
        # Not matched by LLDP neighbour here: a port that is only identified
        # by what it is plugged into can never be found in the wrong place.
        device.matches, device.unmatched = map_node_ports(ports, documented)
    if no_mgmt:
        _drop_management(device)
    return device


def _drop_management(device):
    """Leave the management interfaces of a device out of the check.

    These are the live ports matched to a ``mgmt_only`` interface, with
    their neighbours, and the ``mgmt_only`` interfaces without live port.
    """
    names = {
        name
        for name, match in device.matches.items()
        if match.interface is not None and match.interface.mgmt_only
    }
    device.ports = [port for port in device.ports if port["name"] not in names]
    for name in names:
        device.neighbours.pop(name, None)
        device.matches.pop(name, None)
        device.unchecked.pop(name, None)
    device.unmatched = [i for i in device.unmatched if not i.mgmt_only]


def _lldp_directory(targets, devices, netbox_interfaces):
    """Load what is needed to resolve LLDP identities and build the resolver.

    Besides the selected devices, NetBox data is loaded for the documented
    peers of their interfaces and for neighbours that announce a name NetBox
    knows. None of those devices is logged in to.
    """
    nb = utils.nb
    netbox_devices = {t.device_id: t.device for t in targets if t.device_id}
    interfaces = dict(netbox_interfaces)

    peer_ids = {
        endpoint.device_id
        for device_interfaces in interfaces.values()
        for interface in device_interfaces
        for endpoint in interface.endpoints
        if endpoint.device_id is not None
    } - set(netbox_devices)
    if peer_ids:
        for device in fetch_devices(nb, peer_ids):
            netbox_devices[device["id"]] = device
        interfaces.update(fetch_interfaces(nb, peer_ids))

    known = cabling.Directory(
        [cabling.netbox_device(device) for device in netbox_devices.values()],
        interfaces,
    )
    unknown = sorted(
        {
            neighbour["system_name"]
            for device in devices
            for neighbours in device.neighbours.values()
            for neighbour in neighbours
            if neighbour.get("system_name") and known.resolve_device(neighbour) is None
        }
    )
    if unknown:
        found = [
            device
            for device in find_devices(nb, unknown)
            if device.get("id") not in netbox_devices
        ]
        if found:
            for device in found:
                netbox_devices[device["id"]] = device
            interfaces.update(fetch_interfaces(nb, [d["id"] for d in found]))

    sonic_names = {}
    sonic_aliases = {}
    for device_id, device in netbox_devices.items():
        custom_fields = device.get("custom_fields") or {}
        hwsku = (custom_fields.get("sonic_parameters") or {}).get("hwsku")
        if not hwsku:
            continue
        sonic_names[device_id] = sonic_name_index(
            hwsku, interfaces.get(device_id) or []
        )
        sonic_aliases[device_id] = sonic_alias_index(hwsku)

    return cabling.Directory(
        [cabling.netbox_device(device) for device in netbox_devices.values()],
        interfaces,
        devices,
        sonic_names,
        sonic_aliases,
    )


def _lldp_flat(row, listing):
    """Flatten a result row for the table and CSV."""
    seen = row["seen"]
    # A neighbour that announces no name or port shows as n/a in the
    # listing, as it always did
    missing = "n/a" if listing and seen else ""

    def join(key, default=""):
        values = [str(item[key]) for item in seen if item.get(key)]
        return ", ".join(values) or default

    return {
        "device": row["device"],
        "interface": row["interface"],
        "netbox_interface": row["netbox_name"],
        "mapping": row["mapping"],
        "oper_status": row["oper_status"],
        "expected": ", ".join(
            f"{item['device']}:{item['interface']}" for item in row["expected"]
        ),
        "seen": ", ".join(f"{item['device']}:{item['interface']}" for item in seen),
        "result": row["result"],
        "hint": row["hint"],
        "remote_system": join("system_name", missing),
        "remote_port": join("port_id", missing),
        "port_description": join("port_description"),
        "chassis_id": join("chassis_id"),
        "management_addresses": ", ".join(
            address
            for item in seen
            for address in item.get("management_addresses") or []
        ),
        "age": join("age", missing),
    }


def _lldp_json(rows, devices, failed, compare, counts):
    """Build the JSON document, nested per device."""
    interfaces = {}
    for row in rows:
        interfaces.setdefault(row["device"], []).append(
            {
                "name": row["interface"],
                "netbox_name": row["netbox_name"],
                "mapping": row["mapping"],
                "oper_status": row["oper_status"],
                # Always a list: one endpoint is the rule, a breakout cable
                # modelled on one interface has several, and none is empty
                "expected": row["expected"],
                "seen": row["seen"],
                "result": row["result"] or None,
                "hint": row["hint"] or None,
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "compared_with_netbox": compare,
        "summary": counts,
        "devices": [
            {
                "name": device.name,
                "kind": device.kind,
                "interfaces": interfaces.get(device.name, []),
            }
            for device in devices
        ],
        "failed": failed,
    }


class Lldp(Command):
    """Check the cabling: compare live LLDP neighbours with NetBox."""

    def get_parser(self, prog_name):
        parser = super(Lldp, self).get_parser(prog_name)
        add_selection_arguments(parser)
        parser.add_argument(
            "--no-compare",
            action="store_true",
            help="List the neighbours without comparing them with the cabling in NetBox",
        )
        parser.add_argument(
            "--no-mgmt",
            action="store_true",
            help="Leave management interfaces out of the check",
        )
        parser.add_argument(
            "--interface",
            action="append",
            metavar="PATTERN",
            help="Only show ports whose name on the device or in NetBox matches the pattern (can be used multiple times)",
        )
        parser.add_argument(
            "--result",
            action="append",
            choices=cabling.RESULTS,
            metavar="RESULT",
            help=f"Only show ports with this result (can be used multiple times): {', '.join(cabling.RESULTS)}",
        )
        parser.add_argument(
            "--problems",
            action="store_true",
            help="Only show ports with a finding",
        )
        add_output_arguments(parser)
        add_collection_arguments(parser)
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit with 1 when a device could not be queried, an inventory host had to be left out of the selection, or a port has a result other than ok",
        )
        return parser

    def take_action(self, parsed_args):
        # Without NetBox there is nothing to compare with
        compare = not parsed_args.no_compare and bool(utils.nb)
        try:
            columns = select_columns(
                LLDP_COMPARE_COLUMNS if compare else LLDP_LISTING_COLUMNS,
                parsed_args.column,
                parsed_args.long,
            )
        except RenderError as exc:
            logger.error(str(exc))
            return 1

        # Reading neighbours and link state needs no root
        requests = {
            KIND_NODE: Request(sections=["ports", "lldp"]),
            KIND_SWITCH: Request(sections=["ports", "lldp"]),
        }
        # Inventory hosts the selection left out were not checked. They are
        # logged by the selection, and reported and counted like failed ones.
        skipped = []
        try:
            targets, collection = _collect_hardware(parsed_args, requests, skipped)
        except SelectionError as exc:
            logger.error(str(exc))
            return 1

        netbox_interfaces = {}
        if compare:
            try:
                netbox_interfaces = fetch_interfaces(
                    utils.nb, [t.device_id for t in targets if t.device_id]
                )
            except Exception as exc:
                logger.error(f"Could not load the cabling from NetBox: {exc}")
                return 1

        failed = list(collection.failed)
        devices = []
        for target in targets:
            document = collection.documents.get(target.key)
            if document is None:
                continue
            try:
                devices.append(
                    _lldp_device(
                        target,
                        document,
                        netbox_interfaces.get(target.device_id) or [],
                        compare,
                        parsed_args.no_mgmt,
                    )
                )
            except LldpError as exc:
                failed.append(
                    {
                        "name": target.name,
                        "device_id": target.device_id,
                        "error": str(exc),
                    }
                )
            except Exception as exc:
                failed.append(
                    {
                        "name": target.name,
                        "device_id": target.device_id,
                        "error": f"unparsable output: {type(exc).__name__}: {exc}",
                    }
                )

        if compare:
            try:
                directory = _lldp_directory(targets, devices, netbox_interfaces)
            except Exception as exc:
                logger.error(f"Could not load the cabling from NetBox: {exc}")
                return 1
            rows = cabling.compare(devices, directory, include_idle=parsed_args.long)
        else:
            rows = cabling.neighbour_listing(devices)

        counts = cabling.summary(rows)
        findings = sum(
            count for result, count in counts.items() if result != cabling.RESULT_OK
        )

        shown = [
            row
            for row in rows
            if _matches_interface(
                parsed_args.interface, row["interface"], row["netbox_name"]
            )
            and (not parsed_args.result or row["result"] in parsed_args.result)
            and (
                not parsed_args.problems or row["result"] not in ("", cabling.RESULT_OK)
            )
        ]
        shown = sort_rows(shown, "device", "interface")

        if parsed_args.format == "json":
            document = _lldp_json(shown, devices, skipped + failed, compare, counts)
            write_output(render_json(document), parsed_args.output)
        else:
            flat = [_lldp_flat(row, not compare) for row in shown]
            if parsed_args.format == "csv":
                write_output(render_csv(flat, columns), parsed_args.output)
            elif devices:
                footer = [f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"]
                if compare:
                    footer.append(f"Devices: {len(devices)}   Ports: {len(rows)}")
                else:
                    footer.append(f"Devices: {len(devices)}")
                    neighbors = sum(1 for row in rows if row["seen"])
                    footer.append(f"Neighbors: {neighbors}")
                if counts:
                    footer.append(
                        "   ".join(f"{name}: {count}" for name, count in counts.items())
                    )
                if flat:
                    text = render_table(flat, columns, footer)
                else:
                    text = "\n".join(footer)
                write_output(text, parsed_args.output)

        _warn_failed(failed)
        if parsed_args.strict and (skipped or failed or findings):
            return 1


PACKAGES_COLUMNS = [
    Column("package", "Package"),
    Column("action", "Action"),
    Column("installed", "Installed"),
    Column("candidate", "Candidate"),
    Column("security", "Security"),
]

# One CSV file holds all nodes, the table has a block per node instead
PACKAGES_CSV_COLUMNS = [
    Column("node", "Node"),
    *PACKAGES_COLUMNS,
    Column("reboot_required", "Reboot Required"),
]

PACKAGES_METRICS = [
    Metric(
        name="osism_packages_pending",
        help="Packages the next package upgrade would install or upgrade.",
        key="pending",
    ),
    Metric(
        name="osism_packages_pending_security",
        help="Pending packages that are security updates.",
        key="pending_security",
    ),
    # A failed node has neither count, so an alert on them alone would resolve
    Metric(
        name="osism_packages_query_success",
        help="Whether the node could be queried, 1 or 0. "
        "Without success it has no other sample.",
        key="query_success",
    ),
]

# Share of --timeout for the commands on the node. The rest is for the login,
# so that a slow command is reported by name before the session is aborted.
PACKAGES_COMMAND_SHARE = 0.9


def _known(value):
    """Return a value as shown in a report, ``n/a`` when it is not known."""
    return "n/a" if value is None else value


def _packages_rows(device):
    """Return one flat row per package of a node."""
    return [
        {
            "node": device["name"],
            "package": package["name"],
            "action": package["action"],
            "installed": package["installed"],
            "candidate": package["candidate"],
            "security": _known(package["security"]),
            "reboot_required": device["reboot_required"],
        }
        for package in device["packages"]
    ]


def _packages_csv(devices, columns):
    """Render the CSV report. A node without packages has a row as well."""
    rows = []
    for device in devices:
        node = {"node": device["name"], "reboot_required": device["reboot_required"]}
        rows.extend(_packages_rows(device) or [node])
    return render_csv(rows, columns)


def _packages_prometheus(devices, failed):
    """Render the metrics, with a sample for every selected node."""
    nodes = [{**device, "query_success": 1} for device in devices]
    nodes.extend({"name": device["name"], "query_success": 0} for device in failed)
    nodes.sort(key=lambda node: node["name"])
    return render_prometheus(nodes, PACKAGES_METRICS)


def _packages_table(devices, columns):
    """Render a block per node, followed by the footer."""
    blocks = []
    for device in devices:
        reboot = "" if device["reboot_required"] else "no "
        block = [
            f"{device['name']}: {device['pending']} pending, "
            f"{_known(device['pending_security'])} security, {reboot}reboot required"
        ]
        rows = _packages_rows(device)
        if rows:
            block.append(render_table(rows, columns))
        blocks.append("\n".join(block))

    pending = sum(1 for device in devices if device["pending"])
    reboots = sum(1 for device in devices if device["reboot_required"])
    footer = [
        f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Nodes: {len(devices)}",
        f"Nodes with pending updates: {pending}",
        f"Nodes that require a reboot: {reboots}",
    ]
    return "\n\n".join([*blocks, "\n".join(footer)])


class Packages(Command):
    """Report the pending package updates of nodes.

    Updates the package index of the nodes first, unless --no-refresh is
    given. No package is changed.

    The nodes are those of the play upgrade-packages: the group generic, or
    hosts_default_group if the configuration repository sets it.

    The listed removals can be incomplete. An old kernel can become removable
    only after the upgrade has installed a new one.
    """

    def get_parser(self, prog_name):
        parser = super(Packages, self).get_parser(prog_name)
        parser.add_argument(
            "-l",
            "--limit",
            type=str,
            help="Limit the nodes of the play upgrade-packages to an additional pattern",
        )
        parser.add_argument(
            "--no-refresh",
            action="store_true",
            help="Do not update the package index of the nodes, report what it already lists",
        )
        add_output_arguments(parser, [*FORMATS, "prometheus"])
        # A node loads its whole package index when it never did before
        add_collection_arguments(parser, timeout=300)
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit with 1 when a node could not be queried",
        )
        return parser

    def take_action(self, parsed_args):
        available = (
            PACKAGES_CSV_COLUMNS if parsed_args.format == "csv" else PACKAGES_COLUMNS
        )
        try:
            columns = output_columns(available, parsed_args)
        except RenderError as exc:
            logger.error(str(exc))
            return 1

        sections = ["packages"]
        if not parsed_args.no_refresh:
            # Updating the package index changes the nodes, reading does not
            utils.check_task_lock_and_exit()
            sections.insert(0, "apt_update")
        limit = parsed_args.timeout * PACKAGES_COMMAND_SHARE
        requests = {
            KIND_NODE: Request(
                sections=sections, options=["--timeout", f"{limit:g}"], sudo=True
            )
        }

        try:
            targets, collection = _collect_hardware(
                parsed_args, requests, targets=select_play_targets(parsed_args.limit)
            )
        except SelectionError as exc:
            logger.error(str(exc))
            return 1

        failed = list(collection.failed)
        devices = []
        for target in targets:
            document = collection.documents.get(target.key)
            if document is None:
                continue
            try:
                devices.append({"name": target.name, **parse_packages(document)})
            except PackagesError as exc:
                failed.append(
                    {
                        "name": target.name,
                        "device_id": target.device_id,
                        "error": str(exc),
                    }
                )
            except Exception as exc:
                failed.append(
                    {
                        "name": target.name,
                        "device_id": target.device_id,
                        "error": f"unparsable output: {type(exc).__name__}: {exc}",
                    }
                )

        if parsed_args.format == "json":
            text = render_json(
                {
                    "generated_at": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "devices": devices,
                    "failed": failed,
                }
            )
        elif parsed_args.format == "prometheus":
            text = _packages_prometheus(devices, failed)
        elif parsed_args.format == "csv":
            text = _packages_csv(devices, columns)
        else:
            text = _packages_table(devices, columns)
        write_output(text, parsed_args.output)

        _warn_failed(failed)
        if parsed_args.strict and failed:
            return 1
