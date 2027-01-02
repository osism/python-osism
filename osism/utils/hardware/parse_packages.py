# SPDX-License-Identifier: Apache-2.0

"""Parser for the package sections of the Linux collector (``remote_linux``).

The collector lets apt simulate the next package upgrade and looks up the
versions of every package the simulation lists. Both commands print text for
people, and a wording the parser does not know must not look like a node
without updates. The parser therefore checks what it read against the summary
line of apt.

The packages the play removes after the upgrade are not part of that
transaction, and the summary line does not count them. apt lists them as no
longer required. The list can be incomplete: apt chooses the kernels it
protects from the installed ones, so an old kernel can become removable only
after the upgrade has installed a new one. The play then removes a package
that no report listed.
"""

from collections import Counter
import re
from typing import Any, Dict, List, Optional

# A held package stays behind after every upgrade, and a removal updates
# nothing. Both are reported, and neither is a pending update.
PENDING_ACTIONS = ("install", "upgrade")

UPDATE_COMMAND = "apt-get update"
UPGRADE_COMMAND = "apt-get dist-upgrade"
POLICY_COMMAND = "apt-cache policy"

_KEPT_HEADINGS = (
    "The following packages have been kept back:",
    "The following upgrades have been deferred due to phasing:",
)
_NOT_REQUIRED_HEADINGS = (
    "The following package was automatically installed and is no longer required:",
    "The following packages were automatically installed and are no longer required:",
)
# "   curl (8.5.0-2 => 8.5.0-3)", below a heading
_LISTED = re.compile(r"^   (\S+) \((\S+) => (\S+)\)")
# "   libcurl4t64 (8.5.0-3)", with the candidate and not the installed version
_NOT_REQUIRED = re.compile(r"^   (\S+) \(\S+\)")
# "Inst curl [8.5.0-2] (8.5.0-3 Ubuntu:24.04/noble-updates [amd64])", without
# the version in brackets for a new package
_INSTALL = re.compile(r"^Inst (\S+)(?: \[([^\]]+)\])? \((\S+)")
# "Remv curl [8.5.0-2]"
_REMOVE = re.compile(r"^(?:Remv|Purg) (\S+) \[([^\]]+)\]")
_SUMMARY = re.compile(
    r"^(\d+) upgraded, (\d+) newly installed, (?:(\d+) reinstalled, )?"
    r"(?:(\d+) downgraded, )?(\d+) to remove and (\d+) not upgraded\."
)
# "     8.5.0-3 500" or " *** 8.5.0-2 100", the line of the installed version
_VERSION = re.compile(r"^ (\*\*\*|   ) (\S+) ")


class PackagesError(Exception):
    """The pending updates of a node are not known."""


def parse_packages(document: Dict[str, Any]) -> Dict[str, Any]:
    """Return what the next package upgrade would change on a node.

    Args:
        document: Raw document of the collector with the section
            ``packages``, and ``apt_update`` if the index was updated first

    Returns:
        ``packages`` holds one entry per package, sorted by name, with
        ``name``, ``action``, ``installed``, ``candidate`` and ``security``.
        ``pending`` counts the packages the upgrade would install or upgrade,
        and ``pending_security`` the security updates among them. The packages
        with the action ``remove`` can be incomplete, see above.
        ``security`` and ``pending_security`` are None when no repository of
        the node has a security suite. ``reboot_required`` is a bool.

    Raises:
        PackagesError: A command failed on the node, or its output is not
            understood
    """
    if "apt_update" in document:
        _output(document, "apt_update", UPDATE_COMMAND)
    packages = _simulated_packages(_output(document, "apt_upgrade", UPGRADE_COMMAND))

    repositories = [
        line
        for line in _output(document, "apt_policy", POLICY_COMMAND).splitlines()
        if line.endswith(" Packages")
    ]
    if not repositories:
        raise PackagesError("apt has no package index")
    has_security_suite = any(_is_security_source(line) for line in repositories)

    tables = {}
    if packages:
        tables = _versions(_output(document, "apt_versions", POLICY_COMMAND))
    for package in packages:
        versions = tables.get(package["name"], [])
        package["installed"] = _installed_version(package, versions)
        package["security"] = (
            _is_security_update(package, versions) if has_security_suite else None
        )

    pending = [package for package in packages if package["action"] in PENDING_ACTIONS]
    return {
        "reboot_required": bool(document.get("reboot_required")),
        "pending": len(pending),
        "pending_security": (
            sum(1 for package in pending if package["security"])
            if has_security_suite
            else None
        ),
        "packages": packages,
    }


def _output(document: Dict[str, Any], key: str, command: str) -> str:
    """Return the stdout of a collected command.

    Raises:
        PackagesError: The command did not run or failed. apt prints the
            cause as its first error, and a general one after it.
    """
    result = document.get(key)
    if not isinstance(result, dict):
        raise PackagesError(f"{command}: not collected")
    if result.get("rc") != 0:
        lines = (result.get("err") or "").splitlines()
        errors = [line for line in lines if line.startswith("E: ")]
        reasons = errors or lines[-1:] or [f"exit code {result.get('rc')}"]
        raise PackagesError(f"{command}: {reasons[0]}")
    return result.get("out") or ""


def _simulated_packages(output: str) -> List[Dict[str, Any]]:
    """Return the packages ``apt-get -s -y -V dist-upgrade`` lists, by name.

    ``installed`` is None for a package that is new, and for one that is
    removed after the upgrade, because apt does not print the version then.
    """
    packages: Dict[str, Dict[str, Any]] = {}
    removed: Dict[str, Dict[str, Any]] = {}
    not_required = []
    summary = None
    heading = ""

    for line in output.splitlines():
        if listed := _LISTED.match(line):
            name, installed, candidate = listed.groups()
            if heading in _KEPT_HEADINGS:
                packages[name] = _package(name, "keep", installed, candidate)
        elif heading in _NOT_REQUIRED_HEADINGS and (match := _NOT_REQUIRED.match(line)):
            not_required.append(match.group(1))
        elif install := _INSTALL.match(line):
            name, installed, candidate = install.groups()
            action = "upgrade" if installed else "install"
            packages[name] = _package(name, action, installed, candidate)
        elif remove := _REMOVE.match(line):
            name, installed = remove.groups()
            removed[name] = _package(name, "remove", installed, None)
        elif match := _SUMMARY.match(line):
            summary = [int(count or 0) for count in match.groups()]
        elif not line.startswith(" "):
            heading = line

    if summary is None:
        raise PackagesError(f"{UPGRADE_COMMAND}: no summary line")

    # apt can remove a package for the time of the upgrade and install it
    # again. The installation is what counts then.
    packages = {**removed, **packages}

    # Every action has its own number, so that a package the parser puts under
    # the wrong action is noticed. A reinstallation prints an installed version
    # like an upgrade, and with -y apt refuses a downgrade.
    upgraded, installed, reinstalled, downgraded, to_remove, not_upgraded = summary
    actions = Counter(package["action"] for package in packages.values())
    if downgraded or actions != Counter(
        install=installed,
        upgrade=upgraded + reinstalled,
        remove=to_remove,
        keep=not_upgraded,
    ):
        raise PackagesError(
            f"{UPGRADE_COMMAND}: summary line does not match the listed packages"
        )

    # The play upgrades a package before it removes it as no longer required.
    # One that is kept back is removed as it is.
    for name in not_required:
        package = packages.setdefault(name, _package(name, "remove", None, None))
        if package["action"] == "keep":
            package.update(action="remove", candidate=None)
    return [packages[name] for name in sorted(packages)]


def _package(
    name: str, action: str, installed: Optional[str], candidate: Optional[str]
) -> Dict[str, Any]:
    return {
        "name": name,
        "action": action,
        "installed": installed,
        "candidate": candidate,
    }


def _versions(output: str) -> Dict[str, List[Dict[str, Any]]]:
    """Return the version tables of ``apt-cache policy <names>``, by name.

    A table lists the newest version first. Each version has ``version``,
    ``installed`` and ``security``, which tells whether a security suite
    offers it.
    """
    tables: Dict[str, List[Dict[str, Any]]] = {}
    table: List[Dict[str, Any]] = []
    for line in output.splitlines():
        if match := _VERSION.match(line):
            marker, version = match.groups()
            table.append(
                {"version": version, "installed": marker == "***", "security": False}
            )
        elif line and not line.startswith(" "):
            # "libc6:" or "libc6:i386:"
            table = tables.setdefault(line[:-1], [])
        elif table and _is_security_source(line):
            table[-1]["security"] = True
    return tables


def _is_security_source(line: str) -> bool:
    """Return whether a repository line names a security suite.

    ``500 http://security.ubuntu.com/ubuntu noble-security/main amd64
    Packages`` does. A flat repository has neither suite nor component, and
    its line has fewer fields.
    """
    fields = line.split()
    if len(fields) != 5 or fields[4] != "Packages":
        return False
    return fields[2].rpartition("/")[0].endswith("-security")


def _installed_version(
    package: Dict[str, Any], versions: List[Dict[str, Any]]
) -> Optional[str]:
    """Return the installed version of a package, None for a new one.

    The simulation and the version tables come from two commands. If packages
    change in between, the two disagree, and whether an update is a security
    update cannot be told.

    Raises:
        PackagesError: The versions of the package are not known, or do not
            match the simulation
    """
    if not versions:
        raise PackagesError(f"{POLICY_COMMAND}: no versions of {package['name']}")
    installed = next((v["version"] for v in versions if v["installed"]), None)
    if package["action"] == "remove" and package["installed"] is None:
        matches = installed is not None
    else:
        matches = installed == package["installed"]
    if not matches:
        raise PackagesError(
            f"{POLICY_COMMAND}: {package['name']} changed after the simulation"
        )
    return installed


def _is_security_update(
    package: Dict[str, Any], versions: List[Dict[str, Any]]
) -> bool:
    """Return whether the candidate brings a security update to the node.

    For an installed package, every version between the installed one and the
    candidate counts. A security update is often replaced by a newer regular
    update before a node gets it, and the regular suite is then the only
    source of the candidate.

    A new package fixes nothing on the node, because no older version of it is
    there. It only counts if a security suite offers the candidate itself, as
    for the new kernel of a security update.

    Raises:
        PackagesError: The candidate is not among the versions
    """
    if package["action"] == "remove":
        return False
    names = [version["version"] for version in versions]
    if package["candidate"] not in names:
        raise PackagesError(f"{POLICY_COMMAND}: no versions of {package['name']}")
    offered = versions[names.index(package["candidate"]) :]
    if package["action"] == "install":
        return offered[0]["security"]
    for version in offered:
        if version["installed"]:
            break
        if version["security"]:
            return True
    return False
