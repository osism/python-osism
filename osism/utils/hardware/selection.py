# SPDX-License-Identifier: Apache-2.0

"""Device selection for the live hardware reports.

The reports log in to Linux nodes and SONiC switches. Which devices they
log in to is decided here: NetBox is queried with the filters given on the
command line, every device found is classified as node or switch, and name
patterns narrow the result. Without NetBox the nodes of the Ansible
inventory are the only possible targets.

The result is a list of ``Target`` objects holding plain data, so that the
collection can run in worker threads without touching the NetBox session.
"""

from dataclasses import dataclass, field
import fnmatch
import json
import re
import subprocess
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Union

from loguru import logger
import yaml

from osism import settings
from osism.utils.inventory import get_hosts_from_inventory, get_inventory_path

KIND_NODE = "node"
KIND_SWITCH = "switch"

INVENTORY_PATH = "/ansible/inventory/hosts.yml"
# Read by every generic play. The later file wins.
CONFIGURATION_PATHS = (
    "/opt/configuration/environments/configuration.yml",
    "/opt/configuration/environments/generic/configuration.yml",
)
DEFAULT_PLAY_GROUP = "generic"
DEFAULT_SWITCH_USER = "admin"
DEFAULT_STATUS = "active"

# Options that take slugs and map 1:1 to a NetBox device filter.
SLUG_FILTERS = [
    ("--site", "site", "site"),
    ("--role", "role", "device role"),
    ("--region", "region", "region"),
    ("--site-group", "site_group", "site group"),
    ("--tenant", "tenant", "tenant"),
    ("--tag", "tag", "tag"),
    ("--manufacturer", "manufacturer", "manufacturer"),
    ("--device-type", "device_type", "device type"),
    ("--platform", "platform", "platform"),
]

# Options that take names. NetBox only filters devices by rack_id and
# location_id, so the names are resolved to IDs first.
NAME_FILTERS = [
    ("--rack", "rack", "racks"),
    ("--location", "location", "locations"),
]


class SelectionError(Exception):
    """The selection could not be evaluated or matched no device."""


@dataclass
class Target:
    """One device a report logs in to.

    Attributes:
        name: NetBox device name, or the inventory hostname without NetBox
        hostname: Inventory hostname (custom field ``inventory_hostname``,
            else the device name)
        kind: ``node`` or ``switch``
        address: Address used for SSH, set by ``resolve_addresses``
        user: SSH user, set by ``resolve_addresses``
        device_id: NetBox device ID, ``None`` without NetBox
        device: NetBox device as plain data, empty without NetBox
    """

    name: str
    hostname: str
    kind: str
    address: str = ""
    user: str = ""
    device_id: Optional[int] = None
    device: Dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def key(self) -> Union[int, str]:
        """Return what identifies the device: its NetBox ID, else its name.

        NetBox requires a device name to be unique only within a site and
        tenant, so the name alone is no key for a NetBox device.
        """
        return self.device_id if self.device_id is not None else self.name

    @property
    def hwsku(self) -> Optional[str]:
        custom_fields = self.device.get("custom_fields") or {}
        return (custom_fields.get("sonic_parameters") or {}).get("hwsku")

    def describe(self) -> Dict[str, Any]:
        """Return the device attributes shown in a report."""
        device = self.device
        device_type = device.get("device_type") or {}
        return {
            "name": self.name,
            "inventory_hostname": self.hostname,
            "kind": self.kind,
            "address": self.address,
            "site": _nested(device, "site", "slug"),
            "rack": _nested(device, "rack", "name"),
            "role": _role_slug(device),
            "device_type": device_type.get("model"),
            "manufacturer": _nested(device_type, "manufacturer", "name"),
            "serial": device.get("serial") or None,
        }


def add_selection_arguments(parser) -> None:
    """Add the device selection options shared by the hardware reports."""
    parser.add_argument(
        "names",
        nargs="*",
        metavar="NAME",
        help="Shell-style pattern matched against the device name and the inventory hostname",
    )
    parser.add_argument(
        "--type",
        choices=["all", KIND_NODE, KIND_SWITCH],
        default="all",
        help="Restrict the selection to nodes or switches (default: all)",
    )
    parser.add_argument(
        "--include-unmanaged",
        action="store_true",
        help="Also query SONiC switches that do not match NETBOX_FILTER_CONDUCTOR_SONIC",
    )
    parser.add_argument(
        "-l",
        "--limit",
        type=str,
        help="Limit selected hosts to an additional pattern (Ansible pattern, selects nodes only)",
    )
    for flag, dest, label in SLUG_FILTERS:
        parser.add_argument(
            flag,
            dest=dest,
            action="append",
            metavar="SLUG",
            help=f"Select devices by {label} slug (can be used multiple times)",
        )
    for flag, dest, _ in NAME_FILTERS:
        parser.add_argument(
            flag,
            dest=dest,
            action="append",
            metavar="NAME",
            help=f"Select devices by {dest} name (can be used multiple times)",
        )
    parser.add_argument(
        "--status",
        action="append",
        metavar="STATUS",
        help=f"Select devices by status (default: {DEFAULT_STATUS}, can be used multiple times)",
    )
    parser.add_argument(
        "--filter",
        dest="netbox_filter",
        action="append",
        metavar="KEY=VALUE",
        help="Pass any other NetBox device filter through unchanged (can be used multiple times)",
    )


def uses_netbox_filters(parsed_args) -> bool:
    """Return True when an option was given that only NetBox can evaluate."""
    dests = [dest for _, dest, _ in SLUG_FILTERS + NAME_FILTERS]
    dests.extend(["status", "netbox_filter"])
    return any(getattr(parsed_args, dest, None) for dest in dests)


def build_netbox_query(parsed_args, nb) -> Dict[str, List[Any]]:
    """Translate the filter options into a NetBox device query.

    Values of one option are passed as a list, which NetBox combines the way
    it combines a repeated query parameter. Different options are ANDed.

    Raises:
        SelectionError: A rack or location name is unknown, or a ``--filter``
            value is not of the form ``KEY=VALUE``
    """
    query: Dict[str, List[Any]] = {}

    for _, dest, _ in SLUG_FILTERS:
        values = getattr(parsed_args, dest, None)
        if values:
            query[dest] = list(values)

    for _, dest, endpoint_name in NAME_FILTERS:
        names = getattr(parsed_args, dest, None)
        if not names:
            continue
        endpoint = getattr(nb.dcim, endpoint_name)
        ids: List[Any] = []
        for name in names:
            try:
                found = [record.id for record in endpoint.filter(name=name)]
            except Exception as exc:
                raise SelectionError(f"NetBox {dest} query failed: {exc}")
            if not found:
                raise SelectionError(f"No {dest} named {name} found in NetBox")
            ids.extend(found)
        query[f"{dest}_id"] = ids

    if getattr(parsed_args, "status", None):
        query["status"] = list(parsed_args.status)

    for item in getattr(parsed_args, "netbox_filter", None) or []:
        key, separator, value = item.partition("=")
        if not separator or not key:
            raise SelectionError(f"Invalid filter {item!r}, expected KEY=VALUE")
        query.setdefault(key, []).append(value)

    query.setdefault("status", [DEFAULT_STATUS])
    return query


def load_inventory_hosts(limit: Optional[str] = None) -> List[str]:
    """Return the hosts of the Ansible inventory, optionally limited.

    Raises:
        SelectionError: The inventory could not be loaded
    """
    command = [
        "ansible-inventory",
        "-i",
        get_inventory_path(INVENTORY_PATH),
        "--list",
    ]
    if limit:
        command.extend(["--limit", limit])

    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise SelectionError("Timeout loading inventory.")

    if result.returncode != 0:
        raise SelectionError("Error loading inventory.")

    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise SelectionError("Could not parse inventory.")

    return get_hosts_from_inventory(data)


class _ConfigurationLoader(yaml.SafeLoader):
    """YAML loader that reads a value with a tag of Ansible, ``!vault``, as None."""


_ConfigurationLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def play_group() -> str:
    """Return the hosts pattern of the generic plays, without a limit.

    The plays run on ``hosts_default_group|default('generic')``. Ansible
    evaluates that before it knows a host, so only the configuration files
    can set the variable, and not the inventory. A value given to a single
    play with ``-e`` is not known here.

    Raises:
        SelectionError: A file could not be read, or the value is no plain
            pattern
    """
    group: Any = DEFAULT_PLAY_GROUP
    for path in CONFIGURATION_PATHS:
        try:
            with open(path) as handle:
                configuration = yaml.load(handle, Loader=_ConfigurationLoader)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise SelectionError(f"Could not read {path}: {exc}")
        if isinstance(configuration, dict):
            group = configuration.get("hosts_default_group", group)

    if not isinstance(group, str) or "{{" in group or not _has_pattern(group):
        raise SelectionError(
            f"hosts_default_group is {group!r}, expected an Ansible pattern"
        )
    return group


def _has_pattern(limit: str) -> bool:
    """Return whether a limit names anything.

    Ansible takes a limit of nothing but separators for no limit at all.
    """
    return re.search(r"[^\s,:]", limit) is not None


def select_play_targets(limit: Optional[str] = None) -> List[Target]:
    """Return the nodes a generic play runs on, as ``ansible-playbook`` does.

    A limit only narrows the hosts of the play. Host list and limit are
    evaluated on their own and intersected here, because a pattern that joins
    them, ``<limit>:&<group>``, only applies the group to the last part of a
    limit with commas.

    The nodes come from the inventory alone, because a play also runs on
    hosts without an active NetBox device.

    Raises:
        SelectionError: The limit is blank, the hosts could not be loaded, or
            no host is left
    """
    if limit is not None and not _has_pattern(limit):
        raise SelectionError(f"The limit {limit!r} contains no pattern.")

    group = play_group()
    hosts = load_inventory_hosts(group)
    if limit is not None:
        limited = set(load_inventory_hosts(limit))
        hosts = [host for host in hosts if host in limited]
    if not hosts:
        where = f" and the limit {limit}" if limit is not None else ""
        raise SelectionError(f"No host matched {group}{where}.")

    return [Target(name=host, hostname=host, kind=KIND_NODE) for host in hosts]


def managed_switch_ids(nb) -> Set[int]:
    """Return the IDs of the devices matching NETBOX_FILTER_CONDUCTOR_SONIC.

    Those are the switches ``sonic sync`` operates on, and therefore the ones
    the operator key is deployed to.
    """
    # Imported here: the conductor package is expensive to import and only
    # needed when switches are part of the selection.
    from osism.tasks.conductor.netbox import get_nb_device_query_list_sonic

    ids: Set[int] = set()
    for query in get_nb_device_query_list_sonic():
        for device in nb.dcim.devices.filter(**query):
            ids.add(device.id)
    return ids


def select_targets(
    parsed_args, nb, skipped: Optional[List[Dict[str, Any]]] = None
) -> List[Target]:
    """Evaluate the selection options and return the devices to query.

    Args:
        parsed_args: Namespace holding the options of
            ``add_selection_arguments``
        nb: pynetbox API object, or ``None`` when NetBox is not configured
        skipped: When given, the inventory hosts the selection expected and
            had to leave out are appended to it, as ``{"name": ...,
            "device_id": None, "error": ...}``. They are logged either way.

    Returns:
        Targets sorted by name, without addresses

    Raises:
        SelectionError: The selection could not be evaluated, or it matched
            no device
    """
    if parsed_args.type == KIND_SWITCH and parsed_args.limit:
        raise SelectionError(
            "--type switch and --limit conflict: --limit is an Ansible "
            "pattern and selects nodes only."
        )

    if nb is None:
        targets = _select_from_inventory(parsed_args)
    else:
        targets = _select_from_netbox(parsed_args, nb, skipped)

    if not targets:
        raise SelectionError("No devices matched the selection.")

    return sorted(targets, key=lambda target: target.name)


def resolve_addresses(
    targets: Iterable[Target], resolve_node: Callable[[str], str]
) -> None:
    """Set the SSH address and user of every target.

    Nodes are reached as the operator user at the address ``resolve_node``
    returns for the inventory hostname. Switches are reached at the
    management IP of their config context, else the OOB IP, else the primary
    IP. A switch without any of these keeps an empty address.

    This talks to NetBox for switches without an OOB IP and has to run in
    the main thread, before the collection starts.
    """
    for target in targets:
        if target.kind == KIND_SWITCH:
            target.address, target.user = _switch_access(target.device)
        else:
            target.address = resolve_node(target.hostname)
            target.user = settings.OPERATOR_USER


def _select_from_inventory(parsed_args) -> List[Target]:
    if uses_netbox_filters(parsed_args):
        raise SelectionError(
            "NetBox is not configured, NetBox filters cannot be used. "
            "Select nodes by NAME or --limit."
        )
    if parsed_args.type == KIND_SWITCH:
        raise SelectionError(
            "NetBox is not configured, SONiC switches cannot be discovered."
        )

    hosts = load_inventory_hosts(parsed_args.limit)
    return [
        Target(name=host, hostname=host, kind=KIND_NODE)
        for host in hosts
        if _matches(parsed_args.names, host)
    ]


def _select_from_netbox(
    parsed_args, nb, skipped: Optional[List[Dict[str, Any]]] = None
) -> List[Target]:
    from osism.tasks.conductor.sonic.constants import DEFAULT_SONIC_ROLES

    want_nodes = parsed_args.type in ("all", KIND_NODE)
    # --limit is an Ansible pattern and can only ever select inventory hosts
    want_switches = parsed_args.type in ("all", KIND_SWITCH) and not parsed_args.limit

    inventory_hosts: Set[str] = set()
    if want_nodes:
        inventory_hosts = set(load_inventory_hosts(parsed_args.limit))

    query = build_netbox_query(parsed_args, nb)
    try:
        devices = [dict(record) for record in nb.dcim.devices.filter(**query)]
    except Exception as exc:
        raise SelectionError(f"NetBox device query failed: {exc}")

    managed: Optional[Set[int]] = None
    targets: List[Target] = []
    unmanaged: List[str] = []
    selected_hosts: Set[str] = set()

    for device in devices:
        name = device.get("name") or ""
        hostname = _hostname(device)
        if not name or not _matches(parsed_args.names, name, hostname):
            continue

        if _role_slug(device) in DEFAULT_SONIC_ROLES:
            if not want_switches:
                option = "--limit" if parsed_args.limit else "--type node"
                _skip(
                    parsed_args,
                    name,
                    hostname,
                    f"a SONiC switch, and {option} selects nodes only",
                )
                continue
            if not parsed_args.include_unmanaged:
                if managed is None:
                    try:
                        managed = managed_switch_ids(nb)
                    except Exception as exc:
                        raise SelectionError(
                            f"Could not evaluate NETBOX_FILTER_CONDUCTOR_SONIC: {exc}"
                        )
                if device.get("id") not in managed:
                    unmanaged.append(name)
                    continue
            targets.append(_target(device, KIND_SWITCH))
        elif want_nodes and hostname in inventory_hosts:
            targets.append(_target(device, KIND_NODE))
            selected_hosts.add(hostname)
        elif want_nodes:
            where = " matching --limit" if parsed_args.limit else ""
            _skip(
                parsed_args,
                name,
                hostname,
                f"neither a SONiC switch nor an inventory host{where}",
            )
        else:
            _skip(
                parsed_args,
                name,
                hostname,
                "not a SONiC switch, and --type switch selects switches only",
            )

    if unmanaged:
        logger.warning(
            f"Skipping {len(unmanaged)} SONiC switch(es) not matching "
            f"NETBOX_FILTER_CONDUCTOR_SONIC: {', '.join(sorted(unmanaged))}. "
            "Use --include-unmanaged to query them."
        )

    # Without any narrowing option every inventory host is expected to show
    # up. A host that does not is missing in NetBox or not active there.
    if want_nodes and not parsed_args.names and not uses_netbox_filters(parsed_args):
        unknown = sorted(inventory_hosts - selected_hosts)
        if unknown:
            logger.warning(
                f"Skipping {len(unknown)} inventory host(s) without an active "
                f"NetBox device: {', '.join(unknown)}"
            )
            if skipped is not None:
                skipped.extend(
                    {
                        "name": host,
                        "device_id": None,
                        "error": "no active NetBox device",
                    }
                    for host in unknown
                )

    return targets


def _target(device: Dict[str, Any], kind: str) -> Target:
    return Target(
        name=device["name"],
        hostname=_hostname(device),
        kind=kind,
        device_id=device.get("id"),
        device=device,
    )


def _skip(parsed_args, name: str, hostname: str, reason: str) -> None:
    """Log a device the selection drops.

    A device the user named exactly is logged as a warning, else the only
    message would be that no device matched. A device a wildcard or a
    filter brought in is logged at debug level, there are usually many.
    """
    named = any(pattern in (name, hostname) for pattern in parsed_args.names or [])
    log = logger.warning if named else logger.debug
    log(f"Skipping {name}: {reason}")


def _matches(patterns: Optional[List[str]], *names: str) -> bool:
    if not patterns:
        return True
    return any(
        fnmatch.fnmatchcase(name, pattern) for pattern in patterns for name in names
    )


def _hostname(device: Dict[str, Any]) -> str:
    custom_fields = device.get("custom_fields") or {}
    return custom_fields.get("inventory_hostname") or device.get("name") or ""


def _role_slug(device: Dict[str, Any]) -> Optional[str]:
    # NetBox before 3.6 calls the field device_role
    role = device.get("role") or device.get("device_role") or {}
    return role.get("slug")


def _nested(data: Dict[str, Any], key: str, attribute: str) -> Any:
    return (data.get(key) or {}).get(attribute)


def _address(value: Any) -> str:
    """Return the bare address of a NetBox IP (``10.0.0.1/24`` -> ``10.0.0.1``)."""
    if isinstance(value, dict):
        value = value.get("address")
    return str(value).split("/")[0] if value else ""


def _switch_access(device: Dict[str, Any]) -> tuple:
    management = (device.get("local_context_data") or {}).get("management") or {}
    user = management.get("username") or DEFAULT_SWITCH_USER

    address = _address(management.get("ip")) or _address(device.get("oob_ip"))
    if not address:
        # Falls back to the IP of a management interface, which costs NetBox
        # queries and is therefore only tried when there is no OOB IP field.
        from osism.tasks.conductor.netbox import get_device_oob_ip

        oob = get_device_oob_ip(
            SimpleNamespace(id=device.get("id"), name=device.get("name"), oob_ip=None)
        )
        if oob:
            address = oob[0]
    if not address:
        address = _address(device.get("primary_ip4")) or _address(
            device.get("primary_ip6")
        )
    return address, user
