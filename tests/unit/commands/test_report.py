# SPDX-License-Identifier: Apache-2.0

"""Tests for the ``osism report`` commands.

The first group of tests covers the exit-code contract when loading the
Ansible inventory: a command must return a non-zero exit status when the
inventory query itself cannot be run (a non-zero ansible-inventory return
code, or a timeout), but must keep returning success when the query runs fine
and simply yields no hosts.

The per-command tests then drive the SSH fan-out with mocked
``subprocess.run`` results: parsed rows must land in the printed table with
the documented defaults, while hosts whose output cannot be read or parsed
must end up in the failure summary instead of the table.

The hardware reports (``report transceiver``) select devices through NetBox
and collect over SSH in parallel. Their tests replace selection, collection
and the NetBox interface fetch, and feed the collector documents that are
also used as parser fixtures.
"""

import copy
import csv
import io
import itertools
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from osism.commands import report
from osism.utils.hardware.collect import Collection, Request
from osism.utils.hardware.mapping import Endpoint, NetboxInterface
from osism.utils.hardware.selection import Target

# Lldp is not part of this list: it selects its devices through
# osism.utils.hardware.selection and has tests of its own further down.
COMMANDS = [report.Memory, report.Bgp, report.Status]

# Status requires a positional "type"; the others take no required args.
ARGS = {report.Status: ["bootstrap"]}


def _make(cls):
    cmd = cls(MagicMock(), MagicMock())
    return cmd, cmd.get_parser("test").parse_args(ARGS.get(cls, []))


@pytest.mark.parametrize("cls", COMMANDS)
def test_returns_nonzero_when_inventory_load_fails(cls):
    cmd, parsed_args = _make(cls)
    failed = MagicMock()
    failed.returncode = 1

    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch(
        "osism.commands.report.get_inventory_path",
        return_value="/ansible/inventory/hosts.yml",
    ), patch(
        "osism.commands.report.subprocess.run", return_value=failed
    ):
        result = cmd.take_action(parsed_args)

    assert result == 1


@pytest.mark.parametrize("cls", COMMANDS)
def test_returns_nonzero_when_inventory_load_times_out(cls):
    cmd, parsed_args = _make(cls)

    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch(
        "osism.commands.report.get_inventory_path",
        return_value="/ansible/inventory/hosts.yml",
    ), patch(
        "osism.commands.report.subprocess.run",
        side_effect=subprocess.TimeoutExpired("ansible-inventory", 30),
    ):
        result = cmd.take_action(parsed_args)

    assert result == 1


@pytest.mark.parametrize("cls", COMMANDS)
def test_returns_success_when_inventory_is_empty(cls):
    cmd, parsed_args = _make(cls)
    ok = MagicMock()
    ok.returncode = 0
    ok.stdout = "{}"

    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch(
        "osism.commands.report.get_inventory_path",
        return_value="/ansible/inventory/hosts.yml",
    ), patch(
        "osism.commands.report.subprocess.run", return_value=ok
    ), patch(
        "osism.commands.report.get_hosts_from_inventory", return_value=[]
    ):
        result = cmd.take_action(parsed_args)

    assert not result


# --- per-host SSH fan-out helpers ---


def _proc(returncode=0, stdout="", stderr=""):
    proc = MagicMock()
    proc.returncode = returncode
    proc.stdout = stdout
    proc.stderr = stderr
    return proc


@contextmanager
def _ssh_env(hosts, ssh_results):
    """Patch the inventory pipeline so ``take_action`` iterates ``hosts``.

    ``subprocess.run`` first serves the ansible-inventory call, then hands out
    ``ssh_results`` in order; exception instances in the list are raised.
    """
    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch(
        "osism.commands.report.get_inventory_path",
        return_value="/ansible/inventory/hosts.yml",
    ), patch(
        "osism.commands.report.get_hosts_from_inventory", return_value=hosts
    ), patch(
        "osism.commands.report.resolve_host_with_fallback",
        side_effect=lambda host: host,
    ), patch(
        "osism.commands.report.subprocess.run",
        side_effect=[_proc(stdout="{}"), *ssh_results],
    ):
        yield


# --- Memory ---


def test_memory_sums_memory_over_hosts(capsys):
    cmd, parsed_args = _make(report.Memory)

    with _ssh_env(
        ["host-a", "host-b"],
        [
            _proc(stdout="64\n"),
            _proc(stdout="uuid-a\n"),
            _proc(stdout="128\n"),
            _proc(stdout="uuid-b\n"),
        ],
    ):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "uuid-a" in out
    assert "uuid-b" in out
    assert "Hosts: 2" in out
    assert "Memory: 192 GB" in out


def test_memory_reports_uuid_as_na_when_unreadable(capsys):
    cmd, parsed_args = _make(report.Memory)

    with _ssh_env(["host-a"], [_proc(stdout="64\n"), _proc(returncode=1)]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "n/a" in out
    assert "Hosts: 1" in out
    assert "Memory: 64 GB" in out


def test_memory_skips_host_when_memory_query_fails(capsys, loguru_logs):
    cmd, parsed_args = _make(report.Memory)

    with _ssh_env(
        ["host-a", "host-b"],
        [
            _proc(returncode=1, stderr="ssh: connection refused"),
            _proc(stdout="32\n"),
            _proc(stdout="uuid-b\n"),
        ],
    ):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "Hosts: 1" in out
    assert "Memory: 32 GB" in out
    messages = [record["message"] for record in loguru_logs]
    assert any("Failed to get memory info from host-a" in m for m in messages)
    assert any("Failed to query 1 host(s): host-a" in m for m in messages)


def test_memory_marks_host_failed_on_timeout(loguru_logs):
    cmd, parsed_args = _make(report.Memory)

    with _ssh_env(["host-a"], [subprocess.TimeoutExpired("ssh", 30)]):
        result = cmd.take_action(parsed_args)

    assert not result
    messages = [record["message"] for record in loguru_logs]
    assert any("Timeout connecting to host-a." in m for m in messages)
    assert any("Failed to query 1 host(s): host-a" in m for m in messages)


def test_memory_marks_host_failed_on_unparsable_output(loguru_logs):
    cmd, parsed_args = _make(report.Memory)

    with _ssh_env(["host-a"], [_proc(stdout="lots\n"), _proc(stdout="uuid-a\n")]):
        result = cmd.take_action(parsed_args)

    assert not result
    messages = [record["message"] for record in loguru_logs]
    assert any("Could not parse memory info from host-a." in m for m in messages)
    assert any("Failed to query 1 host(s): host-a" in m for m in messages)


# --- Lldp ---

IFACE_ETH0 = {
    "chassis": {"switch-1": {"id": {"value": "aa:bb:cc"}}},
    "port": {"id": {"value": "Ethernet10"}, "descr": "downlink"},
    "age": "12 days",
}

IFACE_ETH1 = {
    "chassis": {"switch-2": {"id": {"value": "dd:ee:ff"}}},
    "port": {"id": {"value": "Ethernet20"}, "descr": "uplink"},
    "age": "3 days",
}


def _lldp_json(interface):
    return json.dumps({"lldp": {"interface": interface}})


def _listing_document(lldpctl_stdout, ports=("eth0",)):
    """Document of the Linux collector for a node with the given lldpctl output."""
    return {
        "collector": "linux",
        "ports": {
            name: {"kind": "physical", "sysfs": {"operstate": "up"}} for name in ports
        },
        "ip_link": {"rc": 0, "out": "[]", "err": ""},
        "lldpctl": {"rc": 0, "out": lldpctl_stdout, "err": ""},
    }


def _run_listing(lldpctl_stdout, ports=("eth0",)):
    """Run ``report lldp`` for one node without NetBox, as a plain listing."""
    return _run(
        report.Lldp,
        [],
        [_target("host-a", "node")],
        {"host-a": _listing_document(lldpctl_stdout, ports)},
        netbox=False,
    )


def test_lldp_normalizes_single_interface_dict(capsys):
    result, _ = _run_listing(_lldp_json({"eth0": IFACE_ETH0}))

    assert not result
    out = capsys.readouterr().out
    assert "eth0" in out
    assert "switch-1" in out
    assert "Ethernet10" in out
    assert "Neighbors: 1" in out


def test_lldp_handles_interface_list(capsys):
    interfaces = [{"eth0": IFACE_ETH0}, {"eth1": IFACE_ETH1}]

    result, _ = _run_listing(_lldp_json(interfaces), ports=("eth0", "eth1"))

    assert not result
    out = capsys.readouterr().out
    assert "eth0" in out
    assert "eth1" in out
    assert "switch-2" in out
    assert "Ethernet20" in out
    assert "Neighbors: 2" in out


def test_lldp_defaults_missing_neighbor_details(capsys):
    result, _ = _run_listing(_lldp_json({"eth0": {}}))

    assert not result
    out = capsys.readouterr().out
    assert "Neighbors: 1" in out
    # Remote switch, remote port and age all fall back to "n/a".
    assert out.count("n/a") >= 3


def test_lldp_marks_host_failed_on_invalid_json(capsys, loguru_logs):
    result, _ = _run_listing("not json")

    assert not result
    assert "eth0" not in capsys.readouterr().out
    messages = [record["message"] for record in loguru_logs]
    assert any(
        "Failed to query 1 device(s): host-a (unparsable lldpctl output)" in m
        for m in messages
    )


@contextmanager
def _inventory_env(inventory_result, nb=None, configuration=()):
    """Let a hardware report select from an inventory, by default without NetBox.

    Args:
        configuration: Paths of the configuration files
    """
    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch("osism.utils.nb", new=nb, create=True), patch(
        "osism.utils.hardware.selection.get_inventory_path",
        return_value="/ansible/inventory/hosts.yml",
    ), patch(
        "osism.utils.hardware.selection.CONFIGURATION_PATHS", configuration
    ), patch(
        "osism.utils.hardware.selection.subprocess.run",
        side_effect=[inventory_result],
    ) as run, patch(
        "osism.commands.report.collect", return_value=Collection()
    ) as collect:
        yield SimpleNamespace(collect=collect, run=run)


@pytest.mark.parametrize(
    "inventory_result,message",
    [
        (_proc(returncode=1), "Error loading inventory."),
        (
            subprocess.TimeoutExpired(cmd="ansible-inventory", timeout=30),
            "Timeout loading inventory.",
        ),
        # Nothing to check is a failed selection for the cabling check
        (_proc(stdout="{}"), "No devices matched the selection."),
    ],
)
def test_lldp_returns_nonzero_when_nothing_can_be_selected(
    inventory_result, message, loguru_logs
):
    cmd, parsed_args = _make(report.Lldp)

    with _inventory_env(inventory_result) as mocks:
        result = cmd.take_action(parsed_args)

    assert result == 1
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", message)


def test_lldp_limit_keeps_selecting_nodes_from_the_inventory():
    cmd = report.Lldp(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["-l", "compute"])
    inventory = _proc(stdout=json.dumps({"compute": {"hosts": ["host-a", "host-b"]}}))

    with _inventory_env(inventory) as mocks, patch(
        "osism.commands.report.resolve_host_with_fallback",
        side_effect=lambda host: host,
    ):
        cmd.take_action(parsed_args)

    assert mocks.run.call_args.args[0][-2:] == ["--limit", "compute"]
    targets = mocks.collect.call_args.args[0]
    assert [(t.name, t.kind, t.address) for t in targets] == [
        ("host-a", "node", "host-a"),
        ("host-b", "node", "host-b"),
    ]


# --- Bgp ---


def test_bgp_afi_filter_matches_case_insensitively(capsys):
    cmd = report.Bgp(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--afi", "ipv4Unicast"])
    bgp_data = {
        # Deliberately differs in case from the parsed choice "ipv4Unicast".
        "IPv4Unicast": {
            "peers": {"10.0.0.1": {"hostname": "spine-1", "state": "Established"}}
        },
        "l2VpnEvpn": {
            "peers": {"10.0.0.2": {"hostname": "spine-2", "state": "Established"}}
        },
    }

    with _ssh_env(["host-a"], [_proc(stdout=json.dumps(bgp_data))]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "spine-1" in out
    assert "spine-2" not in out
    assert "Sessions: 1" in out


def test_bgp_defaults_missing_peer_fields(capsys):
    cmd, parsed_args = _make(report.Bgp)
    bgp_data = {"ipv4Unicast": {"peers": {"10.0.0.1": {}}}}

    with _ssh_env(["host-a"], [_proc(stdout=json.dumps(bgp_data))]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "10.0.0.1" in out
    assert "n/a" in out
    assert "Sessions: 1" in out
    assert "Established: 0/1" in out


def test_bgp_counts_established_sessions(capsys):
    cmd, parsed_args = _make(report.Bgp)
    bgp_data = {
        "ipv4Unicast": {
            "peers": {
                "10.0.0.1": {"state": "Established"},
                "10.0.0.2": {"state": "Active"},
            }
        }
    }

    with _ssh_env(["host-a"], [_proc(stdout=json.dumps(bgp_data))]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "Sessions: 2" in out
    assert "Established: 1/2" in out


# --- Status ---


def test_status_parses_bootstrap_facts(capsys):
    cmd, parsed_args = _make(report.Status)
    fact = "[bootstrap]\nstatus = True\ntimestamp = 2026-01-01T00:00:00Z\n"

    with _ssh_env(["host-a"], [_proc(stdout=fact)]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "host-a" in out
    assert "True" in out
    assert "2026-01-01T00:00:00Z" in out
    assert "Hosts: 1" in out


def test_status_falls_back_when_section_missing(capsys):
    cmd, parsed_args = _make(report.Status)

    with _ssh_env(["host-a"], [_proc(stdout="[other]\nstatus = True\n")]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "False" in out
    assert "n/a" in out
    assert "Hosts: 1" in out


def test_status_reports_unreachable_host_as_false(capsys, loguru_logs):
    cmd, parsed_args = _make(report.Status)

    with _ssh_env(["host-a"], [_proc(returncode=1)]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "host-a" in out
    assert "False" in out
    assert "n/a" in out
    assert "Hosts: 1" in out
    # An unreachable host is reported in the table, not as a query failure.
    assert not any("Failed to query" in record["message"] for record in loguru_logs)


def test_status_filter_drops_non_matching_rows(capsys):
    cmd = report.Status(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["bootstrap", "--status", "True"])
    fact_a = "[bootstrap]\nstatus = True\ntimestamp = t1\n"
    fact_b = "[bootstrap]\nstatus = False\ntimestamp = t2\n"

    with _ssh_env(["host-a", "host-b"], [_proc(stdout=fact_a), _proc(stdout=fact_b)]):
        result = cmd.take_action(parsed_args)

    assert not result
    out = capsys.readouterr().out
    assert "host-a" in out
    assert "host-b" not in out
    assert "Hosts: 1" in out


def test_status_marks_host_failed_on_unparsable_facts(loguru_logs):
    cmd, parsed_args = _make(report.Status)

    with _ssh_env(["host-a"], [_proc(stdout="status True without a section header\n")]):
        result = cmd.take_action(parsed_args)

    assert not result
    messages = [record["message"] for record in loguru_logs]
    assert any("Could not parse bootstrap info from host-a." in m for m in messages)
    assert any("Failed to query 1 host(s): host-a" in m for m in messages)


# ---------------------------------------------------------------------------
# Hardware reports: shared helpers
# ---------------------------------------------------------------------------

HARDWARE_FIXTURES = Path(__file__).parents[1] / "utils" / "hardware" / "fixtures"


def _document(name):
    return json.loads((HARDWARE_FIXTURES / name).read_text())


def _target(name, kind, device_id=None, **device):
    return Target(
        name=name,
        hostname=name,
        kind=kind,
        address="192.0.2.1",
        user="admin" if kind == "switch" else "dragon",
        device_id=device_id,
        device=dict(device, id=device_id, name=name) if device_id else {},
    )


def _netbox_interface(interface_id, device, name, peer=None, **kwargs):
    endpoints = [Endpoint(device=peer[0], interface=peer[1])] if peer else []
    return NetboxInterface(
        id=interface_id,
        device_id=kwargs.pop("device_id", 1),
        device=device,
        name=name,
        has_cable=bool(peer),
        endpoints=endpoints,
        **kwargs,
    )


@contextmanager
def _hardware_env(
    targets,
    documents,
    failed=(),
    interfaces=None,
    netbox=True,
    netbox_devices=(),
    found_devices=(),
):
    """Replace selection, collection and NetBox for a hardware report.

    Args:
        interfaces: NetBox interfaces per device ID
        netbox_devices: Devices NetBox returns when asked by ID
        found_devices: Devices NetBox returns when asked by name

    Yields the mocks, so that a test can look at what was requested.
    """
    collection = Collection(
        targets=list(targets), documents=dict(documents), failed=list(failed)
    )
    interfaces = interfaces or {}

    def fetch_interfaces(nb, device_ids):
        return {
            device_id: list(interfaces.get(device_id, [])) for device_id in device_ids
        }

    def fetch_devices(nb, device_ids):
        return [dict(d) for d in netbox_devices if d["id"] in set(device_ids)]

    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch(
        "osism.commands.report.select_targets", return_value=list(targets)
    ) as select, patch(
        "osism.commands.report.select_play_targets", return_value=list(targets)
    ) as select_play, patch(
        "osism.commands.report.resolve_addresses"
    ) as resolve, patch(
        "osism.commands.report.collect", return_value=collection
    ) as collect, patch(
        "osism.commands.report.fetch_interfaces", side_effect=fetch_interfaces
    ) as fetch, patch(
        "osism.commands.report.fetch_devices", side_effect=fetch_devices
    ) as devices, patch(
        "osism.commands.report.find_devices",
        return_value=[dict(d) for d in found_devices],
    ) as find, patch(
        "osism.commands.report.sonic_name_index", return_value={}
    ), patch(
        "osism.commands.report.sonic_alias_index", return_value={}
    ), patch(
        "osism.utils.nb", new=MagicMock() if netbox else None, create=True
    ):
        yield SimpleNamespace(
            select=select,
            select_play=select_play,
            resolve=resolve,
            collect=collect,
            fetch=fetch,
            devices=devices,
            find=find,
        )


def _run(cls, argv, *args, **kwargs):
    """Run a hardware report and return ``(exit code, mocks)``."""
    cmd = cls(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(argv)
    with _hardware_env(*args, **kwargs) as mocks:
        return cmd.take_action(parsed_args), mocks


def _logged(records, level, substring):
    return any(r["level"] == level and substring in r["message"] for r in records)


# ---------------------------------------------------------------------------
# report transceiver
# ---------------------------------------------------------------------------

NODE = _target("compute-042", "node", device_id=10, serial="NETBOX-SERIAL")
SWITCH = _target(
    "leaf-1a",
    "switch",
    device_id=1,
    site={"slug": "fra1"},
    rack={"name": "R12"},
    role={"slug": "leaf"},
)
# Keyed like the documents of a collection, by Target.key
DOCUMENTS = {
    NODE.key: _document("linux-mellanox.json"),
    SWITCH.key: _document("sonic-synthetic.json"),
}
INTERFACES = {
    10: [
        _netbox_interface(
            101,
            "compute-042",
            "nic1-port1",
            peer=("leaf-1a", "Eth1/12"),
            device_id=10,
            macs=["b8:ce:f6:aa:00:10"],
        ),
        _netbox_interface(102, "compute-042", "enp59s0f1np1", device_id=10),
        _netbox_interface(103, "compute-042", "bmc", device_id=10, mgmt_only=True),
        _netbox_interface(104, "compute-042", "bond0", device_id=10, type="lag"),
        _netbox_interface(105, "compute-042", "ens9f0", device_id=10),
    ],
    1: [
        _netbox_interface(1, "leaf-1a", "Eth1/1"),
        _netbox_interface(12, "leaf-1a", "Eth1/12", peer=("compute-042", "nic1-port1")),
        _netbox_interface(49, "leaf-1a", "Ethernet48"),
        _netbox_interface(99, "leaf-1a", "eth0", mgmt_only=True),
    ],
}


def _strict_json(text):
    """Parse JSON the way jq does, which rejects NaN and Infinity."""

    def reject(constant):
        raise ValueError(f"{constant} is not JSON")

    return json.loads(text, parse_constant=reject)


def _transceiver_json(argv=(), **kwargs):
    kwargs.setdefault("interfaces", INTERFACES)
    stdout = io.StringIO()
    with patch("sys.stdout", stdout):
        result, mocks = _run(
            report.Transceiver,
            ["--format", "json", *argv],
            kwargs.pop("targets", [NODE, SWITCH]),
            kwargs.pop("documents", DOCUMENTS),
            **kwargs,
        )
    return result, _strict_json(stdout.getvalue()), mocks


def _without_transceiver_info():
    """Return the documents with TRANSCEIVER_INFO of the switch unread."""
    switch = copy.deepcopy(DOCUMENTS[SWITCH.key])
    del switch["db"]["STATE_DB"]["TRANSCEIVER_INFO"]
    switch["errors"]["STATE_DB TRANSCEIVER_INFO"] = "exit code 1"
    return {**DOCUMENTS, SWITCH.key: switch}


def _by_name(document, device):
    (entry,) = [d for d in document["devices"] if d["name"] == device]
    return entry, {i["name"]: i for i in entry["interfaces"]}


def test_transceiver_reports_every_port_of_nodes_and_switches(capsys):
    result, _ = _run(
        report.Transceiver, [], [NODE, SWITCH], DOCUMENTS, interfaces=INTERFACES
    )

    assert not result
    out = capsys.readouterr().out
    for port in ("eno1", "eno2", "ens1f0np0", "ens1f1np1", "Ethernet0", "Ethernet52"):
        assert f"| {port} " in out
    assert "MCP2M00-A003E30L" in out
    assert "MT27800 Family [ConnectX-5]" in out
    assert "Devices: 2" in out
    assert "Ports: 11" in out
    assert "Ports with modules: 6" in out


def test_transceiver_collects_with_one_session_per_device():
    _, mocks = _run(report.Transceiver, [], [NODE, SWITCH], DOCUMENTS)

    targets, requests = mocks.collect.call_args.args
    assert [target.name for target in targets] == ["compute-042", "leaf-1a"]
    assert requests["node"].sections == [
        "ports",
        "lldp",
        "ethtool",
        "module",
        "nic",
        "system",
    ]
    assert requests["node"].sudo is True
    assert requests["node"].options == []
    assert requests["switch"].sections == ["ports", "transceiver", "system"]
    assert requests["switch"].sudo is False
    assert mocks.collect.call_args.kwargs == {"parallel": 10, "timeout": 60}
    mocks.resolve.assert_called_once()


def test_transceiver_options_reach_the_collectors():
    _, mocks = _run(
        report.Transceiver,
        [
            "--include-vf",
            "--include-infiniband",
            "--dom",
            "--parallel",
            "3",
            "--timeout",
            "5",
        ],
        [NODE, SWITCH],
        DOCUMENTS,
    )

    requests = mocks.collect.call_args.args[1]
    assert requests["node"].options == ["--include-vf", "--include-infiniband"]
    assert requests["switch"].sections == ["ports", "transceiver", "system", "dom"]
    assert mocks.collect.call_args.kwargs == {"parallel": 3, "timeout": 5.0}


def test_transceiver_node_rows_carry_port_module_and_nic():
    _, document, _ = _transceiver_json()

    device, ports = _by_name(document, "compute-042")
    assert device["kind"] == "node"
    assert device["system_vendor"] == "Supermicro"
    assert device["system_model"] == "SYS-120C-TN10R"
    # Both serial numbers are kept, the one in NetBox and the one of DMI
    assert device["serial"] == "NETBOX-SERIAL"
    assert device["system_serial"] == "S123456X0A01234"
    assert "hwsku" not in device

    port = ports["ens1f0np0"]
    assert (port["admin_status"], port["oper_status"], port["speed"]) == (
        "up",
        "up",
        25000,
    )
    assert port["kind"] == "physical"
    assert port["transceiver"]["vendor"] == "Mellanox"
    assert port["transceiver"]["part_number"] == "MCP2M00-A003E30L"
    assert port["transceiver"]["serial"] == "MT2114VS01234"
    assert port["transceiver"]["revision"] == "A3"
    assert port["nic"]["vendor"] == "Mellanox Technologies"
    assert port["nic"]["model"] == "MT27800 Family [ConnectX-5]"
    assert port["nic"]["driver"] == "mlx5_core"
    assert port["nic"]["firmware_version"] == "16.35.2000 (MT_0000000080)"
    assert port["lldp_neighbor"] == "leaf-1a"
    assert port["lldp_neighbor_port"] == "Eth1/12"


def test_transceiver_switch_rows_carry_platform_and_software():
    _, document, _ = _transceiver_json()

    device, ports = _by_name(document, "leaf-1a")
    assert device["kind"] == "switch"
    assert device["site"] == "fra1"
    assert device["rack"] == "R12"
    assert device["platform"] == "x86_64-accton_as7326_56x-r0"
    assert device["hwsku"] == "Accton-AS7326-56X"
    assert device["asic"] == "broadcom"
    assert device["os_version"] == "4.5.0-Enterprise_Base"
    assert device["firmware"]["bios"] == "v41.01.00"
    assert ports["Ethernet48"]["transceiver"]["part_number"] == "0W8H6T"
    assert ports["Ethernet48"]["nic"] is None
    assert "eth0" not in ports


@pytest.mark.parametrize(
    "netbox,expected",
    [
        ("NETBOX-SERIAL", "NETBOX-SERIAL (device: S123456X0A01234)"),
        ("S123456X0A01234", "S123456X0A01234"),
        (None, "S123456X0A01234"),
    ],
)
def test_transceiver_table_and_csv_show_both_serial_numbers(capsys, netbox, expected):
    node = _target("compute-042", "node", device_id=10, serial=netbox)

    _run(
        report.Transceiver,
        ["--format", "csv", "--column", "device_serial"],
        [node],
        {node.key: DOCUMENTS[NODE.key]},
    )

    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[0] == ["device_serial"]
    assert {row[0] for row in rows[1:]} == {expected}


def test_transceiver_ports_without_module_are_rows_not_failures():
    result, document, _ = _transceiver_json()

    _, node = _by_name(document, "compute-042")
    _, switch = _by_name(document, "leaf-1a")
    assert node["eno1"]["transceiver"]["present"] is False
    assert switch["Ethernet52"]["transceiver"]["present"] is False
    assert document["failed"] == []
    assert not result


def test_transceiver_shows_netbox_name_and_mapping_method():
    _, document, _ = _transceiver_json()

    node_device, node = _by_name(document, "compute-042")
    switch_device, switch = _by_name(document, "leaf-1a")

    assert (node["ens1f0np0"]["netbox_name"], node["ens1f0np0"]["mapping"]) == (
        "nic1-port1",
        "mac",
    )
    assert node["ens1f0np0"]["netbox_peer_device"] == "leaf-1a"
    assert node["ens1f0np0"]["netbox_peer_interface"] == "Eth1/12"
    assert (node["ens1f1np1"]["netbox_name"], node["ens1f1np1"]["mapping"]) == (
        "enp59s0f1np1",
        "name",
    )
    assert (node["eno1"]["netbox_name"], node["eno1"]["mapping"]) == (None, "none")

    assert (switch["Ethernet0"]["netbox_name"], switch["Ethernet0"]["mapping"]) == (
        "Eth1/1",
        "alias",
    )
    assert (switch["Ethernet48"]["netbox_name"], switch["Ethernet48"]["mapping"]) == (
        "Ethernet48",
        "name",
    )
    assert switch["Ethernet11"]["netbox_peer_device"] == "compute-042"

    # Documented interfaces without a live port. Management and LAG
    # interfaces have no cage and are not expected to show up.
    assert node_device["unmatched_netbox_interfaces"] == ["ens9f0"]
    assert switch_device["unmatched_netbox_interfaces"] == []


def test_transceiver_uses_the_port_config_translation():
    eth1_1 = INTERFACES[1][0]
    cmd = report.Transceiver(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--format", "json"])
    stdout = io.StringIO()

    with _hardware_env([SWITCH], DOCUMENTS, interfaces=INTERFACES), patch(
        "osism.commands.report.sonic_name_index", return_value={"Ethernet10": eth1_1}
    ) as index, patch("sys.stdout", stdout):
        cmd.take_action(parsed_args)

    _, ports = _by_name(json.loads(stdout.getvalue()), "leaf-1a")
    assert (ports["Ethernet10"]["netbox_name"], ports["Ethernet10"]["mapping"]) == (
        "Eth1/1",
        "port-config",
    )
    assert ports["Ethernet0"]["mapping"] == "none"
    # HWSKU read from the switch, since the NetBox device has none here
    assert index.call_args.args[0] == "Accton-AS7326-56X"


def test_transceiver_warns_about_unmatched_netbox_interfaces(capsys, loguru_logs):
    _run(report.Transceiver, [], [NODE, SWITCH], DOCUMENTS, interfaces=INTERFACES)

    assert _logged(
        loguru_logs,
        "WARNING",
        "compute-042: 1 NetBox interface(s) without a live port: ens9f0",
    )
    assert not _logged(loguru_logs, "WARNING", "leaf-1a: ")


def test_transceiver_failed_device_does_not_abort_the_report(capsys, loguru_logs):
    failed = [{"name": "compute-043", "error": "timeout"}]
    targets = [NODE, _target("compute-043", "node", device_id=11), SWITCH]

    result, _ = _run(report.Transceiver, [], targets, DOCUMENTS, failed=failed)

    assert not result
    out = capsys.readouterr().out
    assert "ens1f0np0" in out and "Ethernet0" in out
    assert "Devices: 2" in out
    assert _logged(
        loguru_logs, "WARNING", "Failed to query 1 device(s): compute-043 (timeout)"
    )


def test_transceiver_strict_turns_a_failed_device_into_exit_code_1():
    failed = [{"name": "compute-043", "error": "timeout"}]

    result, _ = _run(report.Transceiver, ["--strict"], [NODE], DOCUMENTS, failed=failed)
    assert result == 1

    result, _ = _run(report.Transceiver, ["--strict"], [NODE], DOCUMENTS)
    assert not result


def test_transceiver_reports_ports_with_unknown_module_presence(loguru_logs):
    result, document, _ = _transceiver_json(documents=_without_transceiver_info())

    assert not result
    _, ports = _by_name(document, "leaf-1a")
    module = ports["Ethernet0"]["transceiver"]
    assert module["present"] is None
    assert module["error"] == "TRANSCEIVER_INFO could not be read"
    assert _logged(
        loguru_logs,
        "WARNING",
        "leaf-1a: module presence unknown on 7 port(s) "
        "(TRANSCEIVER_INFO could not be read): Ethernet0,",
    )


@pytest.mark.parametrize("argv", [["--strict"], ["--strict", "--present"]])
def test_transceiver_strict_counts_ports_with_unknown_module_presence(argv):
    node = copy.deepcopy(DOCUMENTS[NODE.key])
    node["ports"]["ens1f0np0"]["ethtool_m"] = {"rc": 124, "out": "", "err": "timeout"}

    # Also when the row filters hide the ports
    result, _ = _run(report.Transceiver, argv, [NODE], {NODE.key: node})
    assert result == 1
    result, _ = _run(report.Transceiver, argv, [SWITCH], _without_transceiver_info())
    assert result == 1

    result, _ = _run(report.Transceiver, argv[1:], [NODE], {NODE.key: node})
    assert not result


def test_transceiver_lists_failed_devices_in_json():
    failed = [{"name": "compute-043", "error": "Permission denied (publickey)."}]

    _, document, _ = _transceiver_json(failed=failed)

    assert document["failed"] == failed
    assert [device["name"] for device in document["devices"]] == [
        "compute-042",
        "leaf-1a",
    ]
    assert document["generated_at"].endswith("Z")


def test_transceiver_unparsable_document_is_a_failed_device(loguru_logs):
    documents = {**DOCUMENTS, SWITCH.key: {"db": "garbage"}}

    result, document, _ = _transceiver_json(documents=documents)

    assert not result
    (entry,) = document["failed"]
    assert (entry["name"], entry["device_id"]) == ("leaf-1a", 1)
    # The cause is kept, the log at the default level shows it
    assert entry["error"].startswith("unparsable output: AttributeError: ")
    assert [device["name"] for device in document["devices"]] == ["compute-042"]
    assert _logged(loguru_logs, "WARNING", "leaf-1a (unparsable output: Attribute")


def test_transceiver_json_on_stdout_is_one_document(capsys, loguru_logs):
    failed = [{"name": "compute-043", "error": "timeout"}]

    _run(
        report.Transceiver,
        ["--format", "json"],
        [NODE, SWITCH],
        DOCUMENTS,
        failed=failed,
        interfaces=INTERFACES,
    )

    # Warnings go to the log, stdout parses as a whole
    document = json.loads(capsys.readouterr().out)
    assert sorted(document) == ["devices", "failed", "generated_at"]
    assert _logged(loguru_logs, "WARNING", "Failed to query 1 device(s)")


def test_transceiver_json_without_light_is_strict_json():
    """xcvrd writes -inf for a lane without light, which is no JSON."""
    switch = copy.deepcopy(DOCUMENTS[SWITCH.key])
    switch["db"]["STATE_DB"]["TRANSCEIVER_DOM_SENSOR"] = {
        "TRANSCEIVER_DOM_SENSOR|Ethernet1": {
            "type": "hash",
            "value": {
                "temperature": "31.0",
                "rx1power": "-inf",
                "tx1power": "nan",
                "tx1bias": "6.1",
            },
        }
    }

    _, document, _ = _transceiver_json(
        ["--dom"], targets=[SWITCH], documents={SWITCH.key: switch}
    )

    _, ports = _by_name(document, "leaf-1a")
    assert ports["Ethernet1"]["transceiver"]["dom"]["lanes"] == [
        {"rx_power": None, "tx_power": None, "tx_bias": 6.1}
    ]


def test_transceiver_refuses_to_write_invalid_json(capsys, loguru_logs):
    readings = {
        "Ethernet1": {"temperature": float("nan"), "voltage": None, "lanes": []}
    }

    with patch("osism.utils.hardware.parse_sonic.parse_dom", return_value=readings):
        result, _ = _run(
            report.Transceiver, ["--format", "json", "--dom"], [SWITCH], DOCUMENTS
        )

    assert result == 1
    assert capsys.readouterr().out == ""
    assert _logged(loguru_logs, "ERROR", "Cannot render the report as JSON")


def test_transceiver_csv_has_a_header_and_no_footer(capsys):
    _run(
        report.Transceiver,
        ["--format", "csv"],
        [NODE, SWITCH],
        DOCUMENTS,
        interfaces=INTERFACES,
    )

    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[0][:5] == [
        "device_name",
        "interface_name",
        "interface_netbox_name",
        "interface_mapping",
        "interface_admin_status",
    ]
    assert len(rows) == 12
    assert all(len(row) == len(rows[0]) for row in rows)
    by_port = {(row[0], row[1]): row for row in rows[1:]}
    assert by_port[("leaf-1a", "Ethernet0")][2:4] == ["Eth1/1", "alias"]
    # Natural order: Ethernet2 before Ethernet10
    names = [row[1] for row in rows[1:] if row[0] == "leaf-1a"]
    assert names.index("Ethernet2") < names.index("Ethernet10")


def test_transceiver_column_and_long_select_the_columns(capsys):
    _run(
        report.Transceiver,
        ["--format", "csv", "--column", "Serial", "--column", "device_name"],
        [NODE],
        DOCUMENTS,
    )
    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[0] == ["transceiver_serial", "device_name"]
    assert ["MT2114VS01234", "compute-042"] in rows

    _run(report.Transceiver, ["--format", "csv", "--long"], [NODE], DOCUMENTS)
    header = list(csv.reader(io.StringIO(capsys.readouterr().out)))[0]
    assert len(header) == len(report.TRANSCEIVER_COLUMNS)
    assert "nic_driver" in header and "transceiver_vendor_oui" in header


def test_transceiver_rejects_unknown_columns_before_connecting(loguru_logs):
    result, mocks = _run(report.Transceiver, ["--column", "bogus"], [NODE], DOCUMENTS)

    assert result == 1
    mocks.select.assert_not_called()
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", "No valid columns specified")


@pytest.mark.parametrize(
    "argv", [["--column", "Serial"], ["--column", "bogus"], ["--long"]]
)
def test_transceiver_rejects_column_selection_for_json(argv, loguru_logs):
    result, mocks = _run(
        report.Transceiver, ["--format", "json", *argv], [NODE], DOCUMENTS
    )

    assert result == 1
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", "--column and --long only apply")


def test_transceiver_writes_the_report_when_no_port_matches(tmp_path, capsys):
    path = tmp_path / "optics.txt"
    path.write_text("an earlier report\n")

    _run(report.Transceiver, ["--interface", "nothing*"], [NODE], DOCUMENTS)
    _run(
        report.Transceiver,
        ["--interface", "nothing*", "--output", str(path)],
        [NODE],
        DOCUMENTS,
    )

    for text in (capsys.readouterr().out, path.read_text()):
        assert "| Device " in text
        assert "Devices: 1" in text
        assert "Ports: 0" in text
        assert "Ports with modules: 0" in text


def test_transceiver_output_writes_a_file(tmp_path, capsys):
    path = tmp_path / "optics.csv"

    _run(
        report.Transceiver,
        ["--format", "csv", "--output", str(path)],
        [NODE],
        DOCUMENTS,
    )

    assert capsys.readouterr().out == ""
    assert path.read_text().splitlines()[0].startswith("device_name,interface_name")


def test_transceiver_dom_adds_the_readings():
    _, document, _ = _transceiver_json(["--dom"], targets=[NODE])

    _, ports = _by_name(document, "compute-042")
    assert ports["ens1f1np1"]["transceiver"]["dom"]["temperature"] == 33.45
    assert ports["ens1f0np0"]["transceiver"]["dom"] is None

    _, document, _ = _transceiver_json(targets=[NODE])
    _, ports = _by_name(document, "compute-042")
    assert "dom" not in ports["ens1f1np1"]["transceiver"]


def test_transceiver_marks_virtual_functions_and_infiniband_ports():
    target = _target("gpu-001", "node")
    documents = {"gpu-001": _document("linux-mellanox-vf-ib.json")}

    result, document, _ = _transceiver_json(
        ["--include-vf", "--include-infiniband", "--strict"],
        targets=[target],
        documents=documents,
        interfaces={},
    )

    # A virtual function has no module of its own, which is not unknown
    assert not result
    _, ports = _by_name(document, "gpu-001")
    assert {name: port["kind"] for name, port in ports.items()} == {
        "ens3f0np0": "physical",
        "ens3f0v0": "vf",
        "ibp129s0": "infiniband",
    }
    assert ports["ens3f0v0"]["parent"] == "ens3f0np0"


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["--present"], ["ens1f0np0", "ens1f1np1"]),
        (["--oper-status", "down"], ["eno2"]),
        (["--interface", "eno*"], ["eno1", "eno2"]),
        (["--interface", "nic1-*", "--interface", "eno2"], ["eno2", "ens1f0np0"]),
        (
            ["--interface", "ens*", "--present", "--oper-status", "up"],
            ["ens1f0np0", "ens1f1np1"],
        ),
    ],
)
def test_transceiver_row_filters(argv, expected):
    _, document, _ = _transceiver_json(argv, targets=[NODE])

    _, ports = _by_name(document, "compute-042")
    assert sorted(ports) == expected


def test_transceiver_without_netbox_reports_nodes_without_mapping():
    target = _target("compute-042", "node")

    _, document, mocks = _transceiver_json(
        targets=[target],
        documents={target.key: DOCUMENTS[NODE.key]},
        interfaces={},
        netbox=False,
    )

    device, ports = _by_name(document, "compute-042")
    assert ports["ens1f0np0"]["mapping"] == "none"
    assert ports["ens1f0np0"]["netbox_name"] is None
    assert ports["ens1f0np0"]["transceiver"]["vendor"] == "Mellanox"
    assert device["unmatched_netbox_interfaces"] == []
    assert device["site"] is None
    mocks.fetch.assert_not_called()


def test_transceiver_without_netbox_rejects_netbox_filters(loguru_logs):
    cmd = report.Transceiver(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--site", "fra1"])

    with patch(
        "osism.commands.report.ensure_known_hosts_file", return_value=True
    ), patch("osism.utils.nb", new=None, create=True), patch(
        "osism.commands.report.collect"
    ) as collect:
        result = cmd.take_action(parsed_args)

    assert result == 1
    collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", "NetBox is not configured")


def test_transceiver_netbox_failure_after_collection_keeps_the_report(loguru_logs):
    cmd = report.Transceiver(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--format", "json"])
    stdout = io.StringIO()

    with _hardware_env([NODE], DOCUMENTS), patch(
        "osism.commands.report.fetch_interfaces", side_effect=RuntimeError("503")
    ), patch("sys.stdout", stdout):
        result = cmd.take_action(parsed_args)

    assert not result
    _, ports = _by_name(json.loads(stdout.getvalue()), "compute-042")
    assert ports["ens1f0np0"]["mapping"] == "none"
    assert _logged(loguru_logs, "WARNING", "Could not load interfaces from NetBox: 503")


def test_transceiver_dump_raw_writes_the_collected_documents(tmp_path, loguru_logs):
    directory = tmp_path / "capture"

    _run(
        report.Transceiver,
        ["--dump-raw", str(directory)],
        [NODE, SWITCH],
        DOCUMENTS,
    )

    assert sorted(path.name for path in directory.iterdir()) == [
        "compute-042.json",
        "leaf-1a.json",
    ]
    assert json.loads((directory / "leaf-1a.json").read_text()) == DOCUMENTS[SWITCH.key]
    assert _logged(loguru_logs, "INFO", "Wrote 2 raw document(s)")


def test_transceiver_is_registered_as_a_command():
    import configparser

    config = configparser.ConfigParser()
    config.read(Path(__file__).parents[3] / "setup.cfg")

    assert (
        "report transceiver = osism.commands.report:Transceiver"
        in config["options.entry_points"]["osism.commands"]
    )


# ---------------------------------------------------------------------------
# report lldp: comparison with NetBox
# ---------------------------------------------------------------------------

RACK_IDS = {
    "leaf-1a": 1,
    "leaf-1b": 2,
    "mgmt-1": 3,
    "leaf-1c": 4,
    "compute-041": 10,
    "compute-042": 11,
}
RACK_DEVICES = [{"id": device_id, "name": name} for name, device_id in RACK_IDS.items()]


def _rack():
    """NetBox interfaces of a small rack, per device ID.

    Two compute nodes with one port on each of two leaf switches, the BMC of
    compute-041 and the management port of leaf-1a on an OOB switch, and a
    port of leaf-1c that is documented for a node outside the rack.
    """
    counter = itertools.count(1000)
    interfaces = {device_id: {} for device_id in RACK_IDS.values()}

    def get(device, name, **kwargs):
        found = interfaces[RACK_IDS[device]]
        if name not in found:
            found[name] = NetboxInterface(
                id=next(counter),
                device_id=RACK_IDS[device],
                device=device,
                name=name,
                **kwargs,
            )
        return found[name]

    def cable(left, right, **kwargs):
        (left_device, left_name), (right_device, right_name) = (
            left.split(":"),
            right.split(":"),
        )
        a = get(left_device, left_name, **kwargs)
        b = get(right_device, right_name)
        a.has_cable = b.has_cable = True
        a.endpoints.append(
            Endpoint(right_device, right_name, RACK_IDS[right_device], b.id)
        )
        b.endpoints.append(
            Endpoint(left_device, left_name, RACK_IDS[left_device], a.id)
        )

    cable("compute-041:ens1f0", "leaf-1a:Eth1/11")
    cable("compute-041:ens1f1", "leaf-1b:Eth1/11")
    cable("compute-042:ens1f0", "leaf-1a:Eth1/12")
    cable("compute-042:ens1f1", "leaf-1b:Eth1/12")
    cable("compute-041:bmc", "mgmt-1:Eth1/5", mgmt_only=True)
    cable("leaf-1a:eth0", "mgmt-1:Eth1/1", mgmt_only=True)
    get("compute-041", "bond0", type="lag")
    get("leaf-1c", "Eth1/11")
    return {device_id: list(found.values()) for device_id, found in interfaces.items()}


def _ok(text):
    return {"rc": 0, "out": text, "err": ""}


def _node_document(ports):
    """Linux collector document.

    Args:
        ports: ``{name: (link state, "device:port" seen or None)}``
    """
    links = []
    lldp = []
    for name, (link, seen) in ports.items():
        links.append(
            {
                "ifname": name,
                "flags": ["UP"],
                "operstate": link.upper(),
                "address": "02:00:00:00:00:01",
            }
        )
        if seen:
            system, _, port = seen.partition(":")
            lldp.append(
                {
                    name: {
                        "chassis": {system: {"id": {"type": "mac", "value": "x"}}},
                        "port": {"id": {"type": "local", "value": port}},
                        "age": "1 day",
                    }
                }
            )
    return {
        "collector": "linux",
        "ports": {name: {"kind": "physical", "sysfs": {}} for name in ports},
        "ip_link": _ok(json.dumps(links)),
        "lldpctl": _ok(json.dumps({"lldp": {"interface": lldp}})),
    }


def _switch_document(ports, mgmt=None):
    """SONiC collector document.

    Args:
        ports: ``{SONiC name: (alias, link state, "device:port" seen or None)}``
        mgmt: ``(link state, "device:port" seen or None)`` of ``eth0``
    """
    config, state, entries = {}, {}, {}

    def entry(seen):
        system, _, port = seen.partition(":")
        return {
            "value": {
                "lldp_rem_sys_name": system,
                "lldp_rem_port_id": port,
                "lldp_rem_port_id_subtype": "5",
            }
        }

    for name, (alias, link, seen) in ports.items():
        config[f"PORT|{name}"] = {"value": {"alias": alias, "admin_status": "up"}}
        state[f"PORT_TABLE:{name}"] = {"value": {"oper_status": link}}
        if seen:
            entries[f"LLDP_ENTRY_TABLE:{name}"] = entry(seen)
    document = {
        "collector": "sonic",
        "db": {
            "CONFIG_DB": {"PORT": config},
            "APPL_DB": {"PORT_TABLE": state, "LLDP_ENTRY_TABLE": entries},
        },
    }
    if mgmt:
        link, seen = mgmt
        document["mgmt"] = {"eth0": {"operstate": link, "address": "0c:00:00:00:00:01"}}
        if seen:
            entries["LLDP_ENTRY_TABLE:eth0"] = entry(seen)
    return document


def _rack_target(name):
    kind = "node" if name.startswith("compute") else "switch"
    return _target(name, kind, device_id=RACK_IDS[name])


HEALTHY_041 = _node_document(
    {"ens1f0": ("up", "leaf-1a:Eth1/11"), "ens1f1": ("up", "leaf-1b:Eth1/11")}
)
SWAPPED_042 = _node_document(
    {"ens1f0": ("up", "leaf-1b:Eth1/12"), "ens1f1": ("up", "leaf-1a:Eth1/12")}
)
HEALTHY_LEAF_1A = _switch_document(
    {
        "Ethernet10": ("Eth1/11", "up", "compute-041:ens1f0"),
        "Ethernet11": ("Eth1/12", "up", "compute-042:ens1f0"),
    },
    mgmt=("up", "mgmt-1:Eth1/1"),
)


def _lldp(argv, documents, **kwargs):
    """Run ``report lldp`` against the rack; return ``(result, mocks)``."""
    kwargs.setdefault("interfaces", _rack())
    kwargs.setdefault("netbox_devices", RACK_DEVICES)
    targets = kwargs.pop("targets", None) or [_rack_target(name) for name in documents]
    # Keyed like the documents of a collection, by Target.key
    keys = {target.name: target.key for target in targets}
    documents = {keys.get(name, name): document for name, document in documents.items()}
    return _run(report.Lldp, list(argv), targets, documents, **kwargs)


def _lldp_json_report(argv, documents, **kwargs):
    stdout = io.StringIO()
    with patch("sys.stdout", stdout):
        result, mocks = _lldp(["--format", "json", *argv], documents, **kwargs)
    return result, json.loads(stdout.getvalue()), mocks


def _results(document):
    """``{(device, interface): result}`` of a JSON report."""
    return {
        (device["name"], interface["name"]): interface["result"]
        for device in document["devices"]
        for interface in device["interfaces"]
    }


def test_lldp_compares_neighbours_with_netbox(capsys):
    documents = {"compute-041": HEALTHY_041, "compute-042": SWAPPED_042}

    result, _ = _lldp([], documents)

    assert not result
    lines = capsys.readouterr().out.splitlines()
    header = [cell.strip() for cell in lines[1].strip("|").split("|")]
    assert header == ["Device", "Interface", "Expected", "Seen", "Result", "Hint"]
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")] for line in lines[3:7]
    ]
    assert rows == [
        ["compute-041", "ens1f0", "leaf-1a:Eth1/11", "leaf-1a:Eth1/11", "ok", ""],
        ["compute-041", "ens1f1", "leaf-1b:Eth1/11", "leaf-1b:Eth1/11", "ok", ""],
        [
            "compute-042",
            "ens1f0",
            "leaf-1a:Eth1/12",
            "leaf-1b:Eth1/12",
            "swapped",
            "swapped with ens1f1",
        ],
        [
            "compute-042",
            "ens1f1",
            "leaf-1b:Eth1/12",
            "leaf-1a:Eth1/12",
            "swapped",
            "swapped with ens1f0",
        ],
    ]
    assert "Devices: 2   Ports: 4" in lines
    assert "ok: 2   swapped: 2" in lines


def test_lldp_collects_without_root_from_the_selected_devices_only():
    documents = {"compute-041": HEALTHY_041, "leaf-1a": HEALTHY_LEAF_1A}

    _, mocks = _lldp([], documents)

    targets, requests = mocks.collect.call_args.args
    # leaf-1b, mgmt-1 and compute-042 are documented peers, but they were
    # not selected
    assert [target.name for target in targets] == ["compute-041", "leaf-1a"]
    for kind in ("node", "switch"):
        assert requests[kind].sections == ["ports", "lldp"]
        assert requests[kind].sudo is False
    # Their cabling is read from NetBox instead
    assert sorted(mocks.devices.call_args.args[1]) == [2, 3, 11]
    assert sorted(mocks.fetch.call_args_list[1].args[1]) == [2, 3, 11]


def test_lldp_reports_the_findings_of_a_miscabled_rack():
    documents = {
        "compute-041": _node_document(
            {"ens1f0": ("down", None), "ens1f1": ("up", "leaf-1b:Eth1/14")}
        ),
        "compute-042": _node_document(
            {
                "ens1f0": ("up", "leaf-1c:Eth1/11"),
                "ens1f1": ("up", None),
                "ens2f0": ("up", "leaf-1a:Eth1/20"),
            }
        ),
    }
    interfaces = _rack()
    interfaces[11].append(
        NetboxInterface(id=5000, device_id=11, device="compute-042", name="ens2f0")
    )

    _, document, _ = _lldp_json_report([], documents, interfaces=interfaces)

    assert _results(document) == {
        ("compute-041", "ens1f0"): "missing",
        ("compute-041", "ens1f1"): "wrong-port",
        ("compute-042", "ens1f0"): "wrong-device",
        ("compute-042", "ens1f1"): "no-lldp",
        ("compute-042", "ens2f0"): "unexpected",
    }
    assert document["summary"] == {
        "missing": 1,
        "no-lldp": 1,
        "wrong-port": 1,
        "wrong-device": 1,
        "unexpected": 1,
    }


def test_lldp_finds_cables_swapped_between_two_nodes():
    documents = {
        "compute-041": _node_document({"ens1f0": ("up", "leaf-1a:Eth1/12")}),
        "compute-042": _node_document({"ens1f0": ("up", "leaf-1a:Eth1/11")}),
    }

    _, document, _ = _lldp_json_report(["--result", "swapped"], documents)

    hints = {
        device["name"]: device["interfaces"][0]["hint"]
        for device in document["devices"]
    }
    assert hints == {
        "compute-041": "swapped with compute-042:ens1f0",
        "compute-042": "swapped with compute-041:ens1f0",
    }


def test_lldp_json_is_nested_per_device():
    documents = {"compute-041": HEALTHY_041, "compute-042": SWAPPED_042}

    _, document, _ = _lldp_json_report([], documents)

    assert sorted(document) == [
        "compared_with_netbox",
        "devices",
        "failed",
        "generated_at",
        "summary",
    ]
    assert document["compared_with_netbox"] is True
    assert document["summary"] == {"ok": 2, "swapped": 2}
    assert [(d["name"], d["kind"]) for d in document["devices"]] == [
        ("compute-041", "node"),
        ("compute-042", "node"),
    ]
    interface = document["devices"][1]["interfaces"][0]
    assert interface["name"] == "ens1f0"
    assert interface["netbox_name"] == "ens1f0"
    assert interface["mapping"] == "name"
    assert interface["oper_status"] == "up"
    assert interface["expected"] == [{"device": "leaf-1a", "interface": "Eth1/12"}]
    assert interface["result"] == "swapped"
    assert interface["hint"] == "swapped with ens1f1"
    (seen,) = interface["seen"]
    assert (seen["device"], seen["interface"]) == ("leaf-1b", "Eth1/12")
    assert (seen["system_name"], seen["port_id"], seen["age"]) == (
        "leaf-1b",
        "Eth1/12",
        "1 day",
    )
    assert document["devices"][0]["interfaces"][0]["hint"] is None


def test_lldp_checks_the_management_port_of_a_switch_by_default():
    documents = {"leaf-1a": HEALTHY_LEAF_1A}

    _, document, _ = _lldp_json_report([], documents)

    assert _results(document) == {
        ("leaf-1a", "Ethernet10"): "ok",
        ("leaf-1a", "Ethernet11"): "ok",
        ("leaf-1a", "eth0"): "ok",
    }
    by_name = {i["name"]: i for i in document["devices"][0]["interfaces"]}
    assert by_name["eth0"]["netbox_name"] == "eth0"
    assert by_name["eth0"]["expected"] == [{"device": "mgmt-1", "interface": "Eth1/1"}]
    assert by_name["Ethernet10"]["netbox_name"] == "Eth1/11"
    assert by_name["Ethernet10"]["mapping"] == "alias"


def test_lldp_reports_an_unplugged_management_port():
    documents = {
        "leaf-1a": _switch_document(
            {"Ethernet10": ("Eth1/11", "up", "compute-041:ens1f0")},
            mgmt=("down", None),
        )
    }

    _, document, _ = _lldp_json_report(["--interface", "eth0"], documents)

    assert _results(document) == {("leaf-1a", "eth0"): "missing"}


def test_lldp_no_mgmt_leaves_management_interfaces_out():
    documents = {"leaf-1a": HEALTHY_LEAF_1A, "compute-041": HEALTHY_041}

    _, document, _ = _lldp_json_report(["--no-mgmt", "--long"], documents)

    assert ("leaf-1a", "eth0") not in _results(document)
    assert ("compute-041", "bmc") not in _results(document)


def test_lldp_no_mgmt_leaves_a_management_nic_of_a_node_out():
    """An OS-visible NIC documented as mgmt_only, with a neighbour."""
    interfaces = _rack()
    interfaces[RACK_IDS["compute-041"]].append(
        NetboxInterface(
            id=1999,
            device_id=RACK_IDS["compute-041"],
            device="compute-041",
            name="eno1",
            mgmt_only=True,
            has_cable=True,
            endpoints=[Endpoint("mgmt-1", "Eth1/6", RACK_IDS["mgmt-1"])],
        )
    )
    documents = {
        "compute-041": _node_document(
            {
                "ens1f0": ("up", "leaf-1a:Eth1/11"),
                "ens1f1": ("up", "leaf-1b:Eth1/11"),
                "eno1": ("up", "mgmt-1:Eth1/6"),
            }
        )
    }

    result, document, _ = _lldp_json_report(
        ["--no-mgmt", "--long", "--strict"], documents, interfaces=interfaces
    )

    assert _results(document) == {
        ("compute-041", "ens1f0"): "ok",
        ("compute-041", "ens1f1"): "ok",
    }
    assert not result

    _, document, _ = _lldp_json_report([], documents, interfaces=interfaces)

    assert _results(document)[("compute-041", "eno1")] == "ok"


def test_lldp_management_port_without_lldp_data_is_unchecked():
    """LLDP_ENTRY_TABLE lists the front-panel ports only, lldpctl fails."""
    switch = _switch_document(
        {
            "Ethernet10": ("Eth1/11", "up", "compute-041:ens1f0"),
            "Ethernet11": ("Eth1/12", "up", "compute-042:ens1f0"),
        },
        mgmt=("up", None),
    )
    switch["lldpctl"] = {"rc": 1, "out": "", "err": "sudo: a password is required"}

    result, document, _ = _lldp_json_report(["--strict"], {"leaf-1a": switch})

    assert _results(document) == {
        ("leaf-1a", "Ethernet10"): "ok",
        ("leaf-1a", "Ethernet11"): "ok",
        ("leaf-1a", "eth0"): "unchecked",
    }
    by_name = {i["name"]: i for i in document["devices"][0]["interfaces"]}
    assert by_name["eth0"]["hint"] == "lldpctl failed: sudo: a password is required"
    assert document["summary"] == {"ok": 2, "unchecked": 1}
    assert result == 1

    result, _, _ = _lldp_json_report(["--strict", "--no-mgmt"], {"leaf-1a": switch})

    assert not result


def test_lldp_bmc_port_produces_no_finding_on_the_node():
    """The BMC port is documented, cabled, and absent in the operating system."""
    documents = {"compute-041": HEALTHY_041}

    result, document, _ = _lldp_json_report(["--long", "--strict"], documents)

    assert _results(document) == {
        ("compute-041", "ens1f0"): "ok",
        ("compute-041", "ens1f1"): "ok",
    }
    assert not result


def test_lldp_one_sided_when_the_queried_peer_does_not_see_the_node():
    documents = {
        "compute-041": HEALTHY_041,
        "leaf-1a": _switch_document(
            {
                "Ethernet10": ("Eth1/11", "up", None),
                "Ethernet11": ("Eth1/12", "up", "compute-042:ens1f0"),
            },
            mgmt=("up", "mgmt-1:Eth1/1"),
        ),
    }

    _, document, _ = _lldp_json_report([], documents)

    results = _results(document)
    assert results[("compute-041", "ens1f0")] == "one-sided"
    assert results[("compute-041", "ens1f1")] == "ok"
    assert results[("leaf-1a", "Ethernet10")] == "no-lldp"


def test_lldp_looks_up_unknown_neighbours_by_name():
    documents = {
        "compute-041": _node_document(
            {
                "ens1f0": ("up", "leaf-1c.example.com:Eth1/11"),
                "ens1f1": ("up", "leaf-1b:Eth1/11"),
            }
        )
    }

    _, document, mocks = _lldp_json_report(
        [], documents, found_devices=[{"id": 4, "name": "leaf-1c"}]
    )

    assert mocks.find.call_args.args[1] == ["leaf-1c.example.com"]
    interface = document["devices"][0]["interfaces"][0]
    assert interface["result"] == "wrong-device"
    assert interface["hint"] == "seen port has no cable in NetBox"
    assert interface["seen"][0]["device"] == "leaf-1c"


def test_lldp_neighbour_in_another_domain_is_looked_up_by_its_own_name():
    """NetBox documents leaf.a.example, the node sees leaf.b.example."""
    node = NetboxInterface(
        id=2001,
        device_id=RACK_IDS["compute-041"],
        device="compute-041",
        name="ens1f0",
        has_cable=True,
        endpoints=[Endpoint("leaf.a.example", "Eth1/11", 5, 2002)],
    )
    leaf_a = NetboxInterface(
        id=2002,
        device_id=5,
        device="leaf.a.example",
        name="Eth1/11",
        has_cable=True,
        endpoints=[Endpoint("compute-041", "ens1f0", RACK_IDS["compute-041"], 2001)],
    )
    leaf_b = NetboxInterface(
        id=2003, device_id=6, device="leaf.b.example", name="Eth1/11"
    )
    documents = {
        "compute-041": _node_document({"ens1f0": ("up", "leaf.b.example:Eth1/11")})
    }

    _, document, mocks = _lldp_json_report(
        [],
        documents,
        interfaces={RACK_IDS["compute-041"]: [node], 5: [leaf_a], 6: [leaf_b]},
        netbox_devices=[{"id": 5, "name": "leaf.a.example"}],
        found_devices=[{"id": 6, "name": "leaf.b.example"}],
    )

    assert mocks.find.call_args.args[1] == ["leaf.b.example"]
    (interface,) = document["devices"][0]["interfaces"]
    assert interface["result"] == "wrong-device"
    assert interface["hint"] == "seen port has no cable in NetBox"
    assert interface["seen"][0]["device"] == "leaf.b.example"


def test_lldp_neighbour_unknown_to_netbox_is_reported_as_announced():
    documents = {
        "compute-041": _node_document(
            {"ens1f0": ("up", "tor-9:xe-0/0/1"), "ens1f1": ("up", "leaf-1b:Eth1/11")}
        )
    }

    _, document, _ = _lldp_json_report([], documents)

    interface = document["devices"][0]["interfaces"][0]
    assert interface["result"] == "wrong-device"
    assert interface["hint"] == "neighbour unknown to NetBox"
    assert (interface["seen"][0]["device"], interface["seen"][0]["interface"]) == (
        "tor-9",
        "xe-0/0/1",
    )


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["--problems"], [("compute-042", "ens1f0"), ("compute-042", "ens1f1")]),
        (["--result", "ok"], [("compute-041", "ens1f0"), ("compute-041", "ens1f1")]),
        (
            ["--result", "ok", "--result", "swapped", "--interface", "ens1f0"],
            [("compute-041", "ens1f0"), ("compute-042", "ens1f0")],
        ),
        (
            ["--interface", "*f1"],
            [("compute-041", "ens1f1"), ("compute-042", "ens1f1")],
        ),
        (["--result", "missing"], []),
    ],
)
def test_lldp_row_filters(argv, expected):
    documents = {"compute-041": HEALTHY_041, "compute-042": SWAPPED_042}

    _, document, _ = _lldp_json_report(argv, documents)

    assert sorted(_results(document)) == expected
    # The summary keeps counting everything that was checked
    assert document["summary"] == {"ok": 2, "swapped": 2}


def test_lldp_problems_with_nothing_wrong_still_prints_the_summary(capsys):
    result, _ = _lldp(["--problems"], {"compute-041": HEALTHY_041})

    assert not result
    out = capsys.readouterr().out
    assert "ens1f0" not in out
    assert "Devices: 1   Ports: 2" in out
    assert "ok: 2" in out


def test_lldp_long_lists_ports_with_nothing_to_report():
    documents = {
        "compute-041": _node_document(
            {
                "ens1f0": ("up", "leaf-1a:Eth1/11"),
                "ens1f1": ("up", "leaf-1b:Eth1/11"),
                "usb0": ("up", None),
            }
        )
    }

    _, default, _ = _lldp_json_report([], documents)
    _, long, _ = _lldp_json_report(["--long"], documents)

    assert ("compute-041", "usb0") not in _results(default)
    assert _results(long)[("compute-041", "usb0")] is None


def test_lldp_csv_and_columns(capsys, tmp_path):
    documents = {"compute-041": HEALTHY_041, "compute-042": SWAPPED_042}

    _lldp(["--format", "csv"], documents)
    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[0] == ["device", "interface", "expected", "seen", "result", "hint"]
    assert rows[3] == [
        "compute-042",
        "ens1f0",
        "leaf-1a:Eth1/12",
        "leaf-1b:Eth1/12",
        "swapped",
        "swapped with ens1f1",
    ]
    assert len(rows) == 5

    _lldp(["--format", "csv", "--column", "result", "--column", "Device"], documents)
    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[0] == ["result", "device"]

    _lldp(["--format", "csv", "--long"], documents)
    header = list(csv.reader(io.StringIO(capsys.readouterr().out)))[0]
    assert header == [column.key for column in report.LLDP_COMPARE_COLUMNS]

    path = tmp_path / "cabling.csv"
    _lldp(["--format", "csv", "--output", str(path)], documents)
    assert capsys.readouterr().out == ""
    assert path.read_text().startswith("device,interface,expected,seen,result,hint\n")


def test_lldp_json_on_stdout_is_one_document(capsys, loguru_logs):
    documents = {"compute-041": HEALTHY_041}
    failed = [{"name": "compute-042", "error": "timeout"}]
    targets = [_rack_target("compute-041"), _rack_target("compute-042")]

    _lldp(["--format", "json"], documents, failed=failed, targets=targets)

    document = json.loads(capsys.readouterr().out)
    assert document["failed"] == failed
    assert _logged(loguru_logs, "WARNING", "Failed to query 1 device(s)")


@pytest.mark.parametrize(
    "documents,failed,expected",
    [
        ({"compute-041": HEALTHY_041}, [], None),
        ({"compute-042": SWAPPED_042}, [], 1),
        (
            {"compute-041": HEALTHY_041},
            [{"name": "compute-042", "error": "timeout"}],
            1,
        ),
    ],
)
def test_lldp_strict_fails_on_findings_and_failed_devices(documents, failed, expected):
    targets = [_rack_target("compute-041"), _rack_target("compute-042")]

    result, _ = _lldp(["--strict"], documents, failed=failed, targets=targets)
    assert result == expected

    result, _ = _lldp([], documents, failed=failed, targets=targets)
    assert result is None


def test_lldp_strict_ignores_the_row_filters():
    """Hiding a finding must not turn a failed check into a passed one."""
    result, _ = _lldp(["--strict", "--result", "ok"], {"compute-042": SWAPPED_042})

    assert result == 1


def test_lldp_unreachable_device_is_seen_from_the_other_side(loguru_logs):
    documents = {"leaf-1a": HEALTHY_LEAF_1A}
    failed = [{"name": "compute-041", "error": "timeout"}]
    targets = [_rack_target("compute-041"), _rack_target("leaf-1a")]

    result, document, _ = _lldp_json_report(
        [], documents, failed=failed, targets=targets
    )

    assert not result
    assert document["failed"] == failed
    assert [device["name"] for device in document["devices"]] == ["leaf-1a"]
    assert _results(document)[("leaf-1a", "Ethernet10")] == "ok"


def test_lldp_missing_lldpd_is_a_failed_device_with_a_clear_message(loguru_logs):
    broken = dict(HEALTHY_041)
    broken["lldpctl"] = {"rc": 1, "out": "", "err": "unable to connect to socket"}
    documents = {"compute-041": broken, "compute-042": SWAPPED_042}

    result, document, _ = _lldp_json_report([], documents)

    assert not result
    assert document["failed"] == [
        {
            "name": "compute-041",
            "device_id": 10,
            "error": "lldpctl failed: unable to connect to socket",
        }
    ]
    assert [device["name"] for device in document["devices"]] == ["compute-042"]
    assert _logged(
        loguru_logs,
        "WARNING",
        "compute-041 (lldpctl failed: unable to connect to socket)",
    )


def test_lldp_switch_without_any_lldp_data_is_a_failed_device(loguru_logs):
    """An empty LLDP_ENTRY_TABLE says nothing when lldpctl failed as well."""
    switch = _switch_document(
        {"Ethernet10": ("Eth1/11", "up", None)}, mgmt=("up", None)
    )
    switch["lldpctl"] = {
        "rc": 1,
        "out": "",
        "err": "Error response from daemon: Container lldp is not running",
    }

    result, document, _ = _lldp_json_report(["--strict"], {"leaf-1a": switch})

    assert document["failed"] == [
        {
            "name": "leaf-1a",
            "device_id": 1,
            "error": "LLDP neighbours not readable: lldpctl failed: "
            "Error response from daemon: Container lldp is not running",
        }
    ]
    assert document["devices"] == []
    assert result == 1


def test_lldp_unexpected_parser_failure_names_the_exception(loguru_logs):
    with patch(
        "osism.utils.hardware.parse_linux.parse_ports",
        side_effect=KeyError("ifname"),
    ):
        _, document, _ = _lldp_json_report([], {"compute-041": HEALTHY_041})

    assert document["failed"] == [
        {
            "name": "compute-041",
            "device_id": 10,
            "error": "unparsable output: KeyError: 'ifname'",
        }
    ]
    assert _logged(loguru_logs, "WARNING", "unparsable output: KeyError: 'ifname'")


def test_lldp_fails_when_the_cabling_cannot_be_loaded(capsys, loguru_logs):
    cmd = report.Lldp(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args([])

    with _hardware_env(
        [_rack_target("compute-041")], {"compute-041": HEALTHY_041}
    ), patch("osism.commands.report.fetch_interfaces", side_effect=RuntimeError("503")):
        result = cmd.take_action(parsed_args)

    assert result == 1
    assert capsys.readouterr().out == ""
    assert _logged(loguru_logs, "ERROR", "Could not load the cabling from NetBox: 503")


def test_lldp_no_compare_lists_neighbours_without_cabling_data(capsys):
    documents = {"compute-041": HEALTHY_041, "compute-042": SWAPPED_042}

    result, mocks = _lldp(["--no-compare"], documents)

    assert not result
    mocks.fetch.assert_not_called()
    mocks.devices.assert_not_called()
    lines = capsys.readouterr().out.splitlines()
    header = [cell.strip() for cell in lines[1].strip("|").split("|")]
    assert header == [
        "Host",
        "Local Interface",
        "Remote Switch",
        "Remote Port",
        "Port Description",
        "Age",
        "Result",
        "Hint",
    ]
    first = [cell.strip() for cell in lines[3].strip("|").split("|")]
    assert first == ["compute-041", "ens1f0", "leaf-1a", "Eth1/11", "", "1 day", "", ""]
    assert "Devices: 2" in lines
    assert "Neighbors: 4" in lines
    # Swapped cables are not a finding without the documentation
    assert not any("swapped" in line for line in lines)


def test_lldp_no_compare_keeps_the_checks_that_need_no_netbox():
    documents = {
        "compute-041": _node_document(
            {"ens1f0": ("up", "leaf-1a:Ethernet10"), "ens1f1": ("up", None)}
        ),
        "leaf-1a": _switch_document({"Ethernet10": ("Eth1/11", "up", None)}),
    }

    result, document, _ = _lldp_json_report(["--no-compare", "--strict"], documents)

    assert document["compared_with_netbox"] is False
    assert _results(document) == {
        ("compute-041", "ens1f0"): "one-sided",
        ("compute-041", "ens1f1"): "no-lldp",
        ("leaf-1a", "Ethernet10"): "no-lldp",
    }
    assert document["devices"][0]["interfaces"][0]["expected"] == []
    assert result == 1


def test_lldp_without_netbox_is_a_listing_automatically():
    target = _target("compute-041", "node")
    stdout = io.StringIO()

    with patch("sys.stdout", stdout):
        result, mocks = _run(
            report.Lldp,
            ["--format", "json"],
            [target],
            {"compute-041": HEALTHY_041},
            netbox=False,
        )

    document = json.loads(stdout.getvalue())
    assert not result
    assert document["compared_with_netbox"] is False
    assert _results(document) == {
        ("compute-041", "ens1f0"): None,
        ("compute-041", "ens1f1"): None,
    }
    mocks.fetch.assert_not_called()


def test_lldp_selection_options_are_those_of_report_transceiver():
    argv = [
        "leaf-*",
        "--type",
        "switch",
        "--include-unmanaged",
        "--site",
        "fra1",
        "--role",
        "leaf",
        "--rack",
        "R12",
        "--location",
        "Hall 1",
        "--region",
        "eu",
        "--site-group",
        "prod",
        "--tenant",
        "t",
        "--tag",
        "x",
        "--manufacturer",
        "dell",
        "--device-type",
        "s5248f-on",
        "--platform",
        "sonic",
        "--status",
        "planned",
        "--filter",
        "cf_x=1",
        "-l",
        "compute",
    ]
    selection = [
        "names",
        "type",
        "include_unmanaged",
        "limit",
        "site",
        "role",
        "rack",
        "location",
        "region",
        "site_group",
        "tenant",
        "tag",
        "manufacturer",
        "device_type",
        "platform",
        "status",
        "netbox_filter",
    ]

    parsed = [
        cls(MagicMock(), MagicMock()).get_parser("test").parse_args(argv)
        for cls in (report.Lldp, report.Transceiver)
    ]

    assert [getattr(parsed[0], name) for name in selection] == [
        getattr(parsed[1], name) for name in selection
    ]
    assert parsed[0].site == ["fra1"] and parsed[0].limit == "compute"


def test_lldp_passes_the_selection_to_select_targets():
    _, mocks = _lldp(["leaf-*", "--site", "fra1"], {"compute-041": HEALTHY_041})

    parsed_args = mocks.select.call_args.args[0]
    assert parsed_args.names == ["leaf-*"]
    assert parsed_args.site == ["fra1"]


def test_lldp_strict_counts_inventory_hosts_missing_in_netbox_as_not_checked(
    loguru_logs,
):
    """With NetBox configured, the listing selects through NetBox as well."""
    nb = MagicMock()
    nb.dcim.devices.filter.return_value = [
        {
            "id": 10,
            "name": "compute-041",
            "role": {"slug": "compute"},
            "custom_fields": {},
        }
    ]

    def run(*argv):
        cmd = report.Lldp(MagicMock(), MagicMock())
        parsed_args = cmd.get_parser("test").parse_args(
            ["--no-compare", "-l", "compute", "--format", "json", *argv]
        )
        stdout = io.StringIO()
        with patch(
            "osism.commands.report.ensure_known_hosts_file", return_value=True
        ), patch("osism.utils.nb", new=nb, create=True), patch(
            "osism.utils.hardware.selection.load_inventory_hosts",
            return_value=["compute-041", "compute-043"],
        ), patch(
            "osism.commands.report.resolve_addresses"
        ), patch(
            "osism.commands.report.collect",
            side_effect=lambda targets, *args, **kwargs: Collection(
                targets=list(targets), documents={10: HEALTHY_041}
            ),
        ) as collect, patch(
            "sys.stdout", stdout
        ):
            result = cmd.take_action(parsed_args)
        return result, json.loads(stdout.getvalue()), collect

    result, document, collect = run("--strict")

    assert [target.name for target in collect.call_args.args[0]] == ["compute-041"]
    assert document["failed"] == [
        {"name": "compute-043", "device_id": None, "error": "no active NetBox device"}
    ]
    assert result == 1
    assert _logged(
        loguru_logs,
        "WARNING",
        "Skipping 1 inventory host(s) without an active NetBox device: compute-043",
    )
    # Logged once by the selection, not a second time as a failed query
    assert not _logged(loguru_logs, "WARNING", "Failed to query")

    result, _, _ = run()

    assert result is None


# ---------------------------------------------------------------------------
# report packages
# ---------------------------------------------------------------------------

NODE_0 = _target("testbed-node-0", "node")
NODE_1 = _target("testbed-node-1", "node")
PENDING = _document("linux-packages.json")
METALBOX = _document("linux-packages-metalbox.json")
UP_TO_DATE = {
    **PENDING,
    "apt_upgrade": _ok(
        "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
    ),
    "apt_versions": None,
    "reboot_required": False,
}
UNREACHABLE = {
    **PENDING,
    "apt_update": {
        "rc": 100,
        "out": "",
        "err": "E: Failed to fetch http://192.0.2.1/ubuntu/dists/stable/InRelease",
    },
}


def _packages(argv, documents, **kwargs):
    """Run ``report packages`` on two nodes, with the given documents by name."""
    with patch("osism.commands.report.utils.check_task_lock_and_exit") as lock:
        result, mocks = _run(
            report.Packages, argv, [NODE_0, NODE_1], documents, **kwargs
        )
    mocks.lock = lock
    return result, mocks


@contextmanager
def _play_env(hosts, configuration=()):
    """Let ``report packages`` select from an inventory.

    Args:
        hosts: Hosts Ansible finds, per pattern
        configuration: Paths of the configuration files
    """

    def run(command, **kwargs):
        found = hosts[command[command.index("--limit") + 1]]
        return _proc(stdout=json.dumps({"group": {"hosts": found}}))

    # NetBox is configured, and knows none of the hosts
    nb = MagicMock()
    nb.dcim.devices.filter.return_value = []
    with _inventory_env(None, nb, configuration) as mocks, patch(
        "osism.commands.report.resolve_host_with_fallback",
        side_effect=lambda host: host,
    ):
        mocks.run.side_effect = run
        yield mocks
    assert nb.mock_calls == []


@pytest.mark.parametrize(
    "argv,expected",
    [
        ([], ["host-a", "host-b"]),
        (["--limit", "all"], ["host-a", "host-b"]),
        (["-l", "host-b,host-c"], ["host-b"]),
    ],
)
def test_packages_queries_the_hosts_of_the_play(argv, expected):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--no-refresh", *argv])
    hosts = {
        "generic": ["host-a", "host-b"],
        "all": ["host-a", "host-b", "host-c"],
        "host-b,host-c": ["host-b", "host-c"],
    }

    with _play_env(hosts) as mocks:
        cmd.take_action(parsed_args)

    targets = mocks.collect.call_args.args[0]
    assert [(t.name, t.kind) for t in targets] == [(name, "node") for name in expected]


def test_packages_honours_the_configured_group(tmp_path):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--no-refresh"])
    path = tmp_path / "configuration.yml"
    path.write_text("hosts_default_group: compute\n")

    with _play_env({"compute": ["host-c"]}, [str(path)]) as mocks:
        cmd.take_action(parsed_args)

    assert [t.name for t in mocks.collect.call_args.args[0]] == ["host-c"]


@pytest.mark.parametrize("limit", ["", " ", ","])
def test_packages_blank_limit_queries_nothing(limit, loguru_logs):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--no-refresh", "-l", limit])

    with _play_env({}) as mocks:
        result = cmd.take_action(parsed_args)

    assert result == 1
    mocks.run.assert_not_called()
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", f"The limit {limit!r} contains no pattern.")


def test_packages_without_matching_host(loguru_logs):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--no-refresh", "-l", "nothing"])

    # Ansible only warns about a pattern that matches no host
    with _play_env({"generic": ["host-a"], "nothing": []}) as mocks:
        result = cmd.take_action(parsed_args)

    assert result == 1
    mocks.collect.assert_not_called()
    assert _logged(
        loguru_logs, "ERROR", "No host matched generic and the limit nothing."
    )


@pytest.mark.parametrize(
    "inventory_result,message",
    [
        (_proc(returncode=1), "Error loading inventory."),
        (
            subprocess.TimeoutExpired(cmd="ansible-inventory", timeout=30),
            "Timeout loading inventory.",
        ),
    ],
)
def test_packages_inventory_errors(inventory_result, message, loguru_logs):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args(["--no-refresh"])

    with _inventory_env(inventory_result, MagicMock()) as mocks:
        result = cmd.take_action(parsed_args)

    assert result == 1
    assert mocks.run.call_args.kwargs["timeout"] == 30
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", message)


@pytest.mark.parametrize(
    "argv,sections",
    [([], ["apt_update", "packages"]), (["--no-refresh"], ["packages"])],
)
def test_packages_refreshes_unless_told_otherwise(argv, sections):
    _, mocks = _packages(argv, {"testbed-node-0": PENDING})

    # A first refresh alone may take longer than the 60 seconds of the others
    assert mocks.collect.call_args.kwargs["timeout"] == 300
    assert mocks.collect.call_args.args[1] == {
        "node": Request(sections=sections, options=["--timeout", "270"], sudo=True)
    }


def test_packages_timeout_reaches_the_commands_on_the_node():
    _, mocks = _packages(["--timeout", "1200"], {"testbed-node-0": PENDING})

    assert mocks.collect.call_args.kwargs["timeout"] == 1200
    request = mocks.collect.call_args.args[1]["node"]
    assert request.options == ["--timeout", "1080"]


def test_packages_help_names_the_refresh():
    parser = report.Packages(MagicMock(), MagicMock()).get_parser("test")

    assert (
        "Updates the package index of the nodes first, unless --no-refresh is given."
        in " ".join(parser.format_help().split())
    )


def test_packages_refresh_honours_the_task_lock(loguru_logs):
    cmd = report.Packages(MagicMock(), MagicMock())
    parsed_args = cmd.get_parser("test").parse_args([])
    lock = {"locked": True, "user": "dragon", "timestamp": "2026-12-28T10:00:00Z"}

    with _hardware_env([NODE_0], {}) as mocks, patch(
        "osism.utils.is_task_locked", return_value=lock
    ), pytest.raises(SystemExit) as exit_info:
        cmd.take_action(parsed_args)

    assert exit_info.value.code == 1
    mocks.collect.assert_not_called()
    assert _logged(loguru_logs, "ERROR", "Tasks are currently locked by dragon")


def test_packages_no_refresh_ignores_the_task_lock(capsys):
    result, mocks = _packages(["--no-refresh"], {"testbed-node-0": PENDING})

    assert result is None
    mocks.lock.assert_not_called()
    assert "testbed-node-0: 2 pending" in capsys.readouterr().out

    _, mocks = _packages([], {"testbed-node-0": PENDING})
    mocks.lock.assert_called_once_with()


@pytest.mark.parametrize("name", ["table", "csv", "json", "prometheus"])
def test_packages_failed_node_is_never_up_to_date(name, capsys, loguru_logs):
    documents = {"testbed-node-0": UNREACHABLE, "testbed-node-1": UP_TO_DATE}
    error = f"apt-get update: {UNREACHABLE['apt_update']['err']}"

    result, _ = _packages(["--format", name], documents)

    assert not result
    out = capsys.readouterr().out
    if name == "json":
        document = _strict_json(out)
        assert document["failed"] == [
            {"name": "testbed-node-0", "device_id": None, "error": error}
        ]
        assert [d["name"] for d in document["devices"]] == ["testbed-node-1"]
    elif name == "prometheus":
        assert [line for line in out.splitlines() if "testbed-node-0" in line] == [
            'osism_packages_query_success{node="testbed-node-0"} 0'
        ]
        assert 'osism_packages_query_success{node="testbed-node-1"} 1' in out
    else:
        assert "testbed-node-0" not in out
        assert "testbed-node-1" in out
    assert _logged(
        loguru_logs,
        "WARNING",
        f"Failed to query 1 device(s): testbed-node-0 ({error})",
    )


def test_packages_unparsable_document_is_a_failed_device(loguru_logs):
    garbage = {**PENDING, "apt_upgrade": {"rc": 0, "out": 42, "err": ""}}

    result, _ = _packages(["--strict"], {"testbed-node-0": garbage})

    assert result == 1
    assert _logged(
        loguru_logs, "WARNING", "testbed-node-0 (unparsable output: AttributeError: "
    )


def test_packages_strict(loguru_logs):
    failed = [{"name": "testbed-node-1", "error": "timeout"}]
    documents = {"testbed-node-0": PENDING}

    result, _ = _packages([], documents, failed=failed)
    assert not result
    assert _logged(
        loguru_logs, "WARNING", "Failed to query 1 device(s): testbed-node-1 (timeout)"
    )

    result, _ = _packages(["--strict"], documents, failed=failed)
    assert result == 1

    # Pending updates are what the report is for, and no failure
    result, _ = _packages(["--strict"], documents)
    assert not result


def test_packages_table_has_a_block_per_node(capsys):
    _packages([], {"testbed-node-0": PENDING, "testbed-node-1": UP_TO_DATE})

    first, second, footer = capsys.readouterr().out.rstrip("\n").split("\n\n")
    heading, _, header, _, *rows, _ = first.splitlines()
    assert heading == "testbed-node-0: 2 pending, 1 security, reboot required"
    cells = [[cell.strip() for cell in row.split("|")[1:-1]] for row in (header, *rows)]
    assert cells == [
        ["Package", "Action", "Installed", "Candidate", "Security"],
        [
            "containerd.io",
            "keep",
            "2.4.2-1~ubuntu.24.04~noble",
            "2.4.3-1~ubuntu.24.04~noble",
            "no",
        ],
        ["linux-image-6.8.0-163-generic", "install", "", "6.8.0-163.163", "no"],
        ["linux-libc-dev", "upgrade", "6.8.0-151.151", "6.8.0-163.163", "yes"],
        ["python3-toml", "remove", "0.10.2-1", "", "no"],
    ]
    assert second == "testbed-node-1: 0 pending, 0 security, no reboot required"
    date, *counts = footer.splitlines()
    assert date.startswith("Date: ")
    assert counts == [
        "Nodes: 2",
        "Nodes with pending updates: 1",
        "Nodes that require a reboot: 1",
    ]


def test_packages_table_without_nodes(capsys):
    failed = [{"name": "testbed-node-0", "error": "timeout"}]

    _packages([], {}, failed=failed)

    date, *counts = capsys.readouterr().out.splitlines()
    assert date.startswith("Date: ")
    assert counts == [
        "Nodes: 0",
        "Nodes with pending updates: 0",
        "Nodes that require a reboot: 0",
    ]


def test_packages_unknown_security_is_never_zero(capsys):
    documents = {"testbed-node-1": METALBOX}

    _packages([], documents)
    heading, _, _, _, held, upgrade, *_ = capsys.readouterr().out.splitlines()
    assert heading == "testbed-node-1: 1 pending, n/a security, no reboot required"
    for row in (held, upgrade):
        assert row.split("|")[-2].strip() == "n/a"

    _packages(["--format", "csv"], documents)
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert [(row["package"], row["security"]) for row in rows] == [
        ("containerd.io", "n/a"),
        ("linux-libc-dev", "n/a"),
    ]


def test_packages_csv_lists_every_node(capsys):
    header = "node,package,action,installed,candidate,security,reboot_required"

    _packages(
        ["--format", "csv"],
        {"testbed-node-0": PENDING, "testbed-node-1": UP_TO_DATE},
    )
    assert capsys.readouterr().out.splitlines() == [
        header,
        "testbed-node-0,containerd.io,keep,2.4.2-1~ubuntu.24.04~noble,2.4.3-1~ubuntu.24.04~noble,no,yes",
        "testbed-node-0,linux-image-6.8.0-163-generic,install,,6.8.0-163.163,no,yes",
        "testbed-node-0,linux-libc-dev,upgrade,6.8.0-151.151,6.8.0-163.163,yes,yes",
        "testbed-node-0,python3-toml,remove,0.10.2-1,,no,yes",
        "testbed-node-1,,,,,,no",
    ]

    failed = [{"name": "testbed-node-0", "error": "timeout"}]
    _packages(["--format", "csv"], {}, failed=failed)
    assert capsys.readouterr().out.splitlines() == [header]


def test_packages_json(capsys):
    _packages(["--format", "json"], {"testbed-node-0": PENDING})

    document = _strict_json(capsys.readouterr().out)
    assert list(document) == ["generated_at", "devices", "failed"]
    assert document["generated_at"].endswith("Z")
    assert document["failed"] == []
    (device,) = document["devices"]
    assert list(device) == [
        "name",
        "reboot_required",
        "pending",
        "pending_security",
        "packages",
    ]
    assert (device["name"], device["pending"], device["pending_security"]) == (
        "testbed-node-0",
        2,
        1,
    )
    assert device["packages"][2] == {
        "name": "linux-libc-dev",
        "action": "upgrade",
        "installed": "6.8.0-151.151",
        "candidate": "6.8.0-163.163",
        "security": True,
    }

    failed = [{"name": "testbed-node-0", "error": "timeout"}]
    _packages(["--format", "json"], {}, failed=failed)
    document = _strict_json(capsys.readouterr().out)
    assert (document["devices"], document["failed"]) == ([], failed)


def test_packages_prometheus_on_stdout_is_one_document(capsys):
    _packages(
        ["--format", "prometheus"],
        {"testbed-node-0": PENDING, "testbed-node-1": METALBOX},
        failed=[{"name": "testbed-node-2", "error": "timeout"}],
    )

    assert capsys.readouterr().out.splitlines() == [
        "# HELP osism_packages_pending Packages the next package upgrade would "
        "install or upgrade.",
        "# TYPE osism_packages_pending gauge",
        'osism_packages_pending{node="testbed-node-0"} 2',
        'osism_packages_pending{node="testbed-node-1"} 1',
        "# HELP osism_packages_pending_security Pending packages that are "
        "security updates.",
        "# TYPE osism_packages_pending_security gauge",
        'osism_packages_pending_security{node="testbed-node-0"} 1',
        "# HELP osism_packages_query_success Whether the node could be queried, "
        "1 or 0. Without success it has no other sample.",
        "# TYPE osism_packages_query_success gauge",
        'osism_packages_query_success{node="testbed-node-0"} 1',
        'osism_packages_query_success{node="testbed-node-1"} 1',
        'osism_packages_query_success{node="testbed-node-2"} 0',
    ]


@pytest.mark.parametrize("name", ["json", "prometheus"])
@pytest.mark.parametrize("argv", [["--column", "Package"], ["--long"]])
def test_packages_refuses_columns_without_a_table(name, argv, loguru_logs):
    result, mocks = _packages(["--format", name, *argv], {"testbed-node-0": PENDING})

    assert result == 1
    mocks.lock.assert_not_called()
    mocks.select_play.assert_not_called()
    mocks.collect.assert_not_called()
    assert _logged(
        loguru_logs,
        "ERROR",
        "--column and --long only apply to the table and CSV formats",
    )


def test_packages_is_registered_as_a_command():
    import configparser

    config = configparser.ConfigParser()
    config.read(Path(__file__).parents[3] / "setup.cfg")

    assert (
        "report packages = osism.commands.report:Packages"
        in config["options.entry_points"]["osism.commands"]
    )
