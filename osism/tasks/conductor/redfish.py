# SPDX-License-Identifier: Apache-2.0

import json
import re
from datetime import datetime, timedelta, timezone

from dateutil import parser as dateutil_parser
from loguru import logger
from osism.tasks.conductor.utils import get_redfish_connection


def _normalize_redfish_data(data):
    """
    Convert Redfish data values to strings and clean up None values.

    Args:
        data (dict): Dictionary with Redfish resource data

    Returns:
        dict: Dictionary with normalized string values, None values removed
    """
    normalized_data = {}

    for key, value in data.items():
        if value is not None:
            if isinstance(value, (dict, list)):
                # Convert complex objects to JSON strings
                normalized_data[key] = json.dumps(value)
            elif isinstance(value, bool):
                # Convert booleans to lowercase strings
                normalized_data[key] = str(value).lower()
            elif not isinstance(value, str):
                # Convert numbers and other types to strings
                normalized_data[key] = str(value)
            else:
                # Keep strings as-is
                normalized_data[key] = value

    return normalized_data


def get_resources(hostname, resource_type):
    """
    Get Redfish resources for a specific hostname and resource type.

    Args:
        hostname (str): The hostname of the target system
        resource_type (str): The type of resource to retrieve (e.g., EthernetInterfaces)

    Returns:
        list: Retrieved Redfish resources or empty list if failed
    """
    logger.info(
        f"Getting Redfish resources for hostname: {hostname}, resource_type: {resource_type}"
    )

    if resource_type == "EthernetInterfaces":
        return _get_ethernet_interfaces(hostname)
    elif resource_type == "NetworkAdapters":
        return _get_network_adapters(hostname)
    elif resource_type == "NetworkDeviceFunctions":
        return _get_network_device_functions(hostname)

    logger.warning(f"Resource type {resource_type} not supported yet")
    return []


def _get_ethernet_interfaces(hostname):
    """
    Get all EthernetInterfaces from a Redfish-enabled system.

    Args:
        hostname (str): The hostname of the target system

    Returns:
        list: List of EthernetInterface dictionaries
    """
    try:
        # Get Redfish connection using the utility function
        redfish_conn = get_redfish_connection(hostname, ignore_ssl_errors=True)

        if not redfish_conn:
            logger.error(f"Could not establish Redfish connection to {hostname}")
            return []

        ethernet_interfaces = []

        # Navigate through the Redfish service to find EthernetInterfaces
        # Structure: /redfish/v1/Systems/{system_id}/EthernetInterfaces
        for system in redfish_conn.get_system_collection().get_members():
            logger.debug(f"Processing system: {system.identity}")

            # Check if the system has EthernetInterfaces
            if hasattr(system, "ethernet_interfaces") and system.ethernet_interfaces:
                for interface in system.ethernet_interfaces.get_members():
                    try:
                        # Extract relevant information from each EthernetInterface
                        interface_data = {
                            "id": interface.identity,
                            "name": getattr(interface, "name", None),
                            "description": getattr(interface, "description", None),
                            "mac_address": getattr(interface, "mac_address", None),
                            "permanent_mac_address": getattr(
                                interface, "permanent_mac_address", None
                            ),
                            "speed_mbps": getattr(interface, "speed_mbps", None),
                            "mtu_size": getattr(interface, "mtu_size", None),
                            "link_status": getattr(interface, "link_status", None),
                            "interface_enabled": getattr(
                                interface, "interface_enabled", None
                            ),
                        }

                        # Normalize data values to strings and clean up None values
                        interface_data = _normalize_redfish_data(interface_data)

                        ethernet_interfaces.append(interface_data)
                        logger.debug(
                            f"Found EthernetInterface: {interface_data.get('name', interface_data.get('id'))}"
                        )

                    except Exception as exc:
                        logger.warning(
                            f"Error processing EthernetInterface {interface.identity}: {exc}"
                        )
                        continue

        logger.info(
            f"Retrieved {len(ethernet_interfaces)} EthernetInterfaces from {hostname}"
        )
        return ethernet_interfaces

    except Exception as exc:
        logger.error(f"Error retrieving EthernetInterfaces from {hostname}: {exc}")
        return []


def _get_network_adapters(hostname):
    """
    Get all NetworkAdapters from a Redfish-enabled system.

    Args:
        hostname (str): The hostname of the target system

    Returns:
        list: List of NetworkAdapter dictionaries
    """
    try:
        # Get Redfish connection using the utility function
        redfish_conn = get_redfish_connection(hostname, ignore_ssl_errors=True)

        if not redfish_conn:
            logger.error(f"Could not establish Redfish connection to {hostname}")
            return []

        network_adapters = []

        # Navigate through the Redfish service to find NetworkAdapters
        # Structure: /redfish/v1/Chassis/{chassis_id}/NetworkAdapters
        for chassis in redfish_conn.get_chassis_collection().get_members():
            logger.debug(f"Processing chassis: {chassis.identity}")

            # Check if the chassis has NetworkAdapters
            if hasattr(chassis, "network_adapters") and chassis.network_adapters:
                for adapter in chassis.network_adapters.get_members():
                    try:
                        # Extract relevant information from each NetworkAdapter
                        adapter_data = {
                            "id": adapter.identity,
                            "name": getattr(adapter, "name", None),
                            "description": getattr(adapter, "description", None),
                            "manufacturer": getattr(adapter, "manufacturer", None),
                            "model": getattr(adapter, "model", None),
                            "part_number": getattr(adapter, "part_number", None),
                            "serial_number": getattr(adapter, "serial_number", None),
                            "firmware_version": getattr(
                                adapter, "firmware_version", None
                            ),
                        }

                        # Normalize data values to strings and clean up None values
                        adapter_data = _normalize_redfish_data(adapter_data)

                        network_adapters.append(adapter_data)
                        logger.debug(
                            f"Found NetworkAdapter: {adapter_data.get('name', adapter_data.get('id'))}"
                        )

                    except Exception as exc:
                        logger.warning(
                            f"Error processing NetworkAdapter {adapter.identity}: {exc}"
                        )
                        continue

        logger.info(
            f"Retrieved {len(network_adapters)} NetworkAdapters from {hostname}"
        )
        return network_adapters

    except Exception as exc:
        logger.error(f"Error retrieving NetworkAdapters from {hostname}: {exc}")
        return []


def _get_network_device_functions(hostname):
    """
    Get all NetworkDeviceFunctions from a Redfish-enabled system.

    Args:
        hostname (str): The hostname of the target system

    Returns:
        list: List of NetworkDeviceFunction dictionaries with MAC addresses
    """
    try:
        # Get Redfish connection using the utility function
        redfish_conn = get_redfish_connection(hostname, ignore_ssl_errors=True)

        if not redfish_conn:
            logger.error(f"Could not establish Redfish connection to {hostname}")
            return []

        network_device_functions = []

        # Navigate through the Redfish service to find NetworkDeviceFunctions
        # Structure: /redfish/v1/Chassis/{chassis_id}/NetworkAdapters/{adapter_id}/NetworkDeviceFunctions
        for chassis in redfish_conn.get_chassis_collection().get_members():
            logger.debug(f"Processing chassis: {chassis.identity}")

            # Check if the chassis has NetworkAdapters
            if hasattr(chassis, "network_adapters") and chassis.network_adapters:
                for adapter in chassis.network_adapters.get_members():
                    logger.debug(f"Processing NetworkAdapter: {adapter.identity}")

                    try:
                        for (
                            device_func
                        ) in adapter.network_device_functions.get_members():
                            try:
                                # Extract MAC address from Ethernet configuration
                                mac_address = None
                                permanent_mac_address = None

                                # Try to get MAC from ethernet configuration
                                if (
                                    hasattr(device_func, "ethernet")
                                    and device_func.ethernet
                                ):
                                    ethernet_config = device_func.ethernet
                                    mac_address = getattr(
                                        ethernet_config, "mac_address", None
                                    )
                                    permanent_mac_address = getattr(
                                        ethernet_config, "permanent_mac_address", None
                                    )

                                # Extract relevant information from each NetworkDeviceFunction
                                device_func_data = {
                                    "id": device_func.identity,
                                    "name": getattr(device_func, "name", None),
                                    "description": getattr(
                                        device_func, "description", None
                                    ),
                                    "device_enabled": getattr(
                                        device_func, "device_enabled", None
                                    ),
                                    "ethernet_enabled": getattr(
                                        device_func, "ethernet_enabled", None
                                    ),
                                    "mac_address": mac_address,
                                    "permanent_mac_address": permanent_mac_address,
                                    "adapter_id": adapter.identity,
                                    "adapter_name": getattr(adapter, "name", None),
                                }

                                # Normalize data values to strings and clean up None values
                                device_func_data = _normalize_redfish_data(
                                    device_func_data
                                )

                                network_device_functions.append(device_func_data)
                                logger.debug(
                                    f"Found NetworkDeviceFunction: {device_func_data.get('name', device_func_data.get('id'))}"
                                )

                            except Exception as exc:
                                logger.warning(
                                    f"Error processing NetworkDeviceFunction {device_func.identity}: {exc}"
                                )
                                continue
                    except Exception as exc:
                        logger.warning(
                            f"Error processing NetworkAdapter {adapter.identity}: {exc}"
                        )
                        continue

        logger.info(
            f"Retrieved {len(network_device_functions)} NetworkDeviceFunctions from {hostname}"
        )
        return network_device_functions

    except Exception as exc:
        logger.error(f"Error retrieving NetworkDeviceFunctions from {hostname}: {exc}")
        return []


def _utcnow():
    """Return the current time in UTC. Tests patch this to control the clock."""
    return datetime.now(timezone.utc)


def _parse_redfish_datetime(value, local_offset=None):
    """
    Parse a Redfish DateTime into a timezone-aware datetime.

    Args:
        value (str): The DateTime property of a Redfish manager
        local_offset (str): The DateTimeLocalOffset property, used when value
            carries no UTC offset of its own

    Returns:
        datetime: Timezone-aware datetime, or None if value cannot be parsed
            or its UTC offset is unknown
    """
    try:
        parsed = dateutil_parser.isoparse(value)
    except (ValueError, TypeError):
        return None

    if parsed.tzinfo is not None:
        return parsed

    if not isinstance(local_offset, str):
        return None
    match = re.fullmatch(r"([+-])(\d{2}):(\d{2})", local_offset)
    if not match:
        return None

    sign, hours, minutes = match.groups()
    offset = timedelta(hours=int(hours), minutes=int(minutes))
    try:
        tz = timezone(-offset if sign == "-" else offset)
    except ValueError:
        return None

    return parsed.replace(tzinfo=tz)


def get_clock(hostname):
    """
    Get the clock of every Redfish manager of a system next to the conductor clock.

    Conductor time is the midpoint of two timestamps the conductor worker
    takes directly before and after the GET of each manager resource. The
    offset is Redfish time minus conductor time in seconds, positive when the
    controller clock is ahead.

    The offset is an estimate good to roughly +/-1 second: BMCs usually
    report DateTime in whole seconds, and the window around the GET also
    covers any retry sushy makes after a transient connection error.

    A manager that cannot be read is returned as a row with its identity as
    manager_id, None for the clock fields and the exception text in error.
    Every other row has error set to None.

    Args:
        hostname (str): The hostname of the target system

    Returns:
        list: One dictionary per manager or empty list if failed
    """
    try:
        redfish_conn = get_redfish_connection(hostname, ignore_ssl_errors=True)

        if not redfish_conn:
            logger.error(f"Could not establish Redfish connection to {hostname}")
            return []

        collection = redfish_conn.get_manager_collection()
        clocks = []

        for identity in collection.members_identities:
            try:
                # sushy issues the GET for the manager resource in get_member
                before = _utcnow()
                manager = collection.get_member(identity)
                after = _utcnow()
                conductor_time = before + (after - before) / 2

                manager_id = manager.identity
                value = manager.datetime
                local_offset = manager.datetimelocaloffset
                redfish_time = _parse_redfish_datetime(value, local_offset)

                if value is None:
                    logger.warning(
                        f"Manager {manager_id} on {hostname} does not report DateTime"
                    )
                elif redfish_time is None:
                    logger.warning(
                        f"Manager {manager_id} on {hostname} reports DateTime {value!r} that cannot be compared with the conductor clock"
                    )

                offset_seconds = None
                if redfish_time is not None:
                    conductor_time = conductor_time.astimezone(redfish_time.tzinfo)
                    offset_seconds = round(
                        (redfish_time - conductor_time).total_seconds(), 3
                    )

                clocks.append(
                    {
                        "manager_id": manager_id,
                        "datetime": value,
                        "datetime_local_offset": local_offset,
                        "conductor_datetime": conductor_time.isoformat(
                            timespec="milliseconds"
                        ),
                        "offset_seconds": offset_seconds,
                        "error": None,
                    }
                )

            except Exception as exc:
                logger.warning(f"Error reading manager {identity} on {hostname}: {exc}")
                clocks.append(
                    {
                        "manager_id": identity,
                        "datetime": None,
                        "datetime_local_offset": None,
                        "conductor_datetime": None,
                        "offset_seconds": None,
                        "error": str(exc),
                    }
                )

        logger.info(f"Retrieved {len(clocks)} manager clocks from {hostname}")
        return clocks

    except Exception as exc:
        logger.error(f"Error retrieving manager clocks from {hostname}: {exc}")
        return []


def get_firmware(hostname):
    """
    Get the firmware inventory of a system from its Redfish update service.

    Every entry the controller lists is returned, in the controller's order.
    This can include previous or rollback images. Values are passed through
    as the controller sent them, None for a value it omits.

    An entry that cannot be read is returned as a row with its member path as
    id, None for the other values and the exception text in error. Every
    other row has error set to None.

    Args:
        hostname (str): The hostname of the target system

    Returns:
        list: One dictionary per inventory entry or empty list if failed
    """
    try:
        redfish_conn = get_redfish_connection(hostname, ignore_ssl_errors=True)

        if not redfish_conn:
            logger.error(f"Could not establish Redfish connection to {hostname}")
            return []

        collection = redfish_conn.get_update_service().firmware_inventory
        firmware = []

        # get_members() would drop an entry that answers 404 and abort on any
        # other error, so each entry is read on its own
        for identity in collection.members_identities:
            try:
                entry = collection.get_member(identity)
                firmware.append(
                    {
                        "id": entry.identity,
                        "name": entry.name,
                        "version": entry.version,
                        "updateable": entry.updateable,
                        "manufacturer": entry.manufacturer,
                        "release_date": entry.release_date,
                        "software_id": entry.software_id,
                        "lowest_supported_version": entry.lowest_supported_version,
                        "error": None,
                    }
                )

            except Exception as exc:
                logger.warning(
                    f"Error reading firmware inventory entry {identity} on {hostname}: {exc}"
                )
                firmware.append(
                    {
                        "id": identity,
                        "name": None,
                        "version": None,
                        "updateable": None,
                        "manufacturer": None,
                        "release_date": None,
                        "software_id": None,
                        "lowest_supported_version": None,
                        "error": str(exc),
                    }
                )

        logger.info(
            f"Retrieved {len(firmware)} firmware inventory entries from {hostname}"
        )
        return firmware

    except Exception as exc:
        logger.error(f"Error retrieving firmware inventory from {hostname}: {exc}")
        return []
