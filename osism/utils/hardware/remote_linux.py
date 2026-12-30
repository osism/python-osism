# SPDX-License-Identifier: Apache-2.0

"""Collector for Linux nodes, executed on the node itself.

This file is piped to ``python3 -`` over SSH. It must stay self-contained:
standard library only, no imports from ``osism``, and no syntax newer than
Python 3.6, because it runs with whatever interpreter the node has.

It only gathers raw command output and sysfs values and prints them as one
JSON document. The one exception is the section ``apt_update``, which updates
the package index of the node. All parsing happens on the manager
(``parse_linux``, ``parse_lldp``, ``parse_packages``), where it can be tested
against captured documents.
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time

VERSION = 1
SYS_NET = "/sys/class/net"
SYS_DMI = "/sys/class/dmi/id"
REBOOT_REQUIRED = "/var/run/reboot-required"

ARPHRD_ETHER = "1"
ARPHRD_INFINIBAND = "32"

SYSFS_ATTRIBUTES = [
    "address",
    "carrier",
    "dev_port",
    "duplex",
    "mtu",
    "operstate",
    "phys_port_name",
    "speed",
    "type",
]

# phys_port_name of a switchdev representor, e.g. pf0vf3 or c1pf0sf2
REPRESENTOR = re.compile(r"pf\d+(vf|sf)\d+$")

# apt translates its output, and the parser reads the English one
C_LOCALE = ["env", "LC_ALL=C"]
# A package below a heading of apt-get -V, e.g. "   curl (8.5.0-2 => 8.5.0-3)"
LISTED_PACKAGE = re.compile(r"^   (\S+) \(", re.MULTILINE)


def run(argv, timeout=20):
    """Run a command and return its exit code and output as a dict."""
    try:
        process = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=timeout,
        )
    except OSError as exc:
        return {"rc": 127, "out": "", "err": str(exc)}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "out": "", "err": "timeout"}
    return {
        "rc": process.returncode,
        "out": process.stdout,
        "err": process.stderr.strip(),
    }


def within(seconds, runner=run, clock=time.monotonic):
    """Return a runner whose commands share ``seconds``, counted from now."""
    deadline = clock() + seconds

    def limited(argv, timeout=None):
        return runner(argv, timeout=max(0, deadline - clock()))

    return limited


def read(path):
    """Return the stripped content of a file, or None when it is unreadable."""
    try:
        with open(path) as handle:
            return handle.read().strip()
    except (IOError, OSError):
        return None


def port_kind(name, sys_net=SYS_NET):
    """Classify a network device.

    Returns ``physical``, ``vf`` or ``infiniband`` for a port backed by
    hardware, and None for everything else: bonds, bridges, VLANs and other
    virtual devices have no ``device`` link, and switchdev representors stand
    for a function of the NIC, not for a port.
    """
    base = os.path.join(sys_net, name)
    if not os.path.exists(os.path.join(base, "device")):
        return None

    link_type = read(os.path.join(base, "type"))
    if link_type == ARPHRD_INFINIBAND:
        return "infiniband"
    if link_type != ARPHRD_ETHER:
        return None

    if os.path.exists(os.path.join(base, "device", "physfn")):
        return "vf"
    if REPRESENTOR.search(read(os.path.join(base, "phys_port_name")) or ""):
        return None
    return "physical"


def list_ports(kinds, sys_net=SYS_NET):
    """Return ``{name: kind}`` for the ports of the requested kinds."""
    try:
        names = sorted(os.listdir(sys_net))
    except OSError:
        return {}
    ports = {}
    for name in names:
        kind = port_kind(name, sys_net)
        if kind in kinds:
            ports[name] = kind
    return ports


def collect_port(name, kind, sys_net=SYS_NET, runner=run):
    """Collect identity and link state of one port."""
    base = os.path.join(sys_net, name)
    port = {
        "kind": kind,
        "sysfs": dict(
            (attribute, read(os.path.join(base, attribute)))
            for attribute in SYSFS_ATTRIBUTES
        ),
        "pci": os.path.basename(os.path.realpath(os.path.join(base, "device"))),
        "ethtool_P": runner(["ethtool", "-P", name]),
    }
    if kind == "vf":
        try:
            port["physfn"] = sorted(
                os.listdir(os.path.join(base, "device", "physfn", "net"))
            )
        except OSError:
            port["physfn"] = []
    if kind == "infiniband":
        port["infiniband"] = collect_infiniband(base, port["sysfs"].get("dev_port"))
    return port


def collect_infiniband(base, dev_port):
    """Collect link state and rate of an InfiniBand port.

    The netdev of an IPoIB port only knows its IB device. State and rate
    are kept per port of that device, numbered from 1, while ``dev_port``
    counts from 0.
    """
    directory = os.path.join(base, "device", "infiniband")
    try:
        devices = sorted(os.listdir(directory))
    except OSError:
        return {}
    if not devices:
        return {}
    try:
        number = int(dev_port) + 1
    except (TypeError, ValueError):
        number = 1
    port = os.path.join(directory, devices[0], "ports", str(number))
    return {
        "device": devices[0],
        "port": number,
        "state": read(os.path.join(port, "state")),
        "rate": read(os.path.join(port, "rate")),
    }


def section_ports(document, ports, sys_net, runner):
    document["ip_link"] = runner(["ip", "-j", "-d", "link", "show"])
    for name, kind in ports.items():
        document["ports"][name].update(collect_port(name, kind, sys_net, runner))


def section_lldp(document, ports, sys_net, runner):
    document["lldpctl"] = runner(["lldpctl", "-f", "json"])


def section_ethtool(document, ports, sys_net, runner):
    for name in ports:
        document["ports"][name].update(
            {
                "ethtool": runner(["ethtool", name]),
                "ethtool_i": runner(["ethtool", "-i", name]),
                "ethtool_fec": runner(["ethtool", "--show-fec", name]),
            }
        )


def section_module(document, ports, sys_net, runner):
    # Fails for a port without a cage and for an empty cage. That is a
    # result, not an error, and is kept with its exit code.
    for name in ports:
        document["ports"][name]["ethtool_m"] = runner(["ethtool", "-m", name])


def section_nic(document, ports, sys_net, runner):
    # Several ports can share one PCI function, and devlink reports per
    # function, so each address is queried once.
    cache = {}
    for name in ports:
        address = os.path.basename(
            os.path.realpath(os.path.join(sys_net, name, "device"))
        )
        if address not in cache:
            cache[address] = {
                "lspci": runner(["lspci", "-D", "-vmm", "-nn", "-s", address]),
                "devlink": runner(["devlink", "-j", "dev", "info", "pci/" + address]),
            }
        document["ports"][name].update(cache[address])


def section_system(document, ports, sys_net, runner):
    document["dmi"] = dict(
        (attribute, read(os.path.join(SYS_DMI, attribute)))
        for attribute in ("sys_vendor", "product_name", "product_serial")
    )


def section_apt_update(document, ports, sys_net, runner):
    # Without the option, apt keeps the old index of an unreachable
    # repository and still reports success.
    document["apt_update"] = runner(
        C_LOCALE + ["apt-get", "-o", "APT::Update::Error-Mode=any", "update"]
    )


def section_packages(document, ports, sys_net, runner):
    # This has to match the task of the play upgrade-packages that upgrades.
    # With -y, apt refuses what it refuses there, for example a downgrade.
    # The play removes packages in a later task. With --autoremove, the
    # simulation would remove a package that the play upgrades first, so apt
    # only lists these packages, also on a node that hides the list.
    upgrade = runner(
        C_LOCALE
        + ["apt-get", "-s", "-y", "-V"]
        + ["-o", "APT::Get::HideAutoRemove=false", "dist-upgrade"]
    )
    policy = C_LOCALE + ["apt-cache", "policy"]
    names = sorted(set(LISTED_PACKAGE.findall(upgrade["out"])))
    document["apt_upgrade"] = upgrade
    document["apt_policy"] = runner(policy)
    # Without a name, the command would only list the repositories again
    document["apt_versions"] = runner(policy + names) if names else None
    document["reboot_required"] = os.path.exists(REBOOT_REQUIRED)


SECTIONS = {
    "ports": section_ports,
    "lldp": section_lldp,
    "ethtool": section_ethtool,
    "module": section_module,
    "nic": section_nic,
    "system": section_system,
    "apt_update": section_apt_update,
    "packages": section_packages,
}


def collect(sections, kinds, sys_net=SYS_NET, runner=run):
    """Run the requested sections and return the document."""
    ports = list_ports(kinds, sys_net)
    document = {
        "collector": "linux",
        "version": VERSION,
        "hostname": socket.gethostname(),
        "sections": sections,
        "ports": dict((name, {}) for name in ports),
    }
    for section in sections:
        SECTIONS[section](document, ports, sys_net, runner)
    return document


def main(argv=None, sys_net=SYS_NET, runner=run, stream=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sections", default="ports")
    parser.add_argument("--include-vf", action="store_true")
    parser.add_argument("--include-infiniband", action="store_true")
    parser.add_argument(
        "--timeout",
        type=float,
        help="Seconds all commands together may take (default: 20 per command)",
    )
    arguments = parser.parse_args(argv)

    sections = [name for name in arguments.sections.split(",") if name]
    unknown = [name for name in sections if name not in SECTIONS]
    if unknown:
        sys.stderr.write("unknown section(s): %s\n" % ", ".join(unknown))
        return 2

    kinds = ["physical"]
    if arguments.include_vf:
        kinds.append("vf")
    if arguments.include_infiniband:
        kinds.append("infiniband")

    if arguments.timeout is not None:
        runner = within(arguments.timeout, runner)

    json.dump(collect(sections, kinds, sys_net, runner), stream or sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
