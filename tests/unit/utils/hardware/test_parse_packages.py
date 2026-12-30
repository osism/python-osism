# SPDX-License-Identifier: Apache-2.0

"""Unit tests for ``osism.utils.hardware.parse_packages``.

``linux-packages-noble.json`` is a capture. The other two are written by hand:
``linux-packages.json`` is a node with a package of every kind, and
``linux-packages-metalbox.json`` one without a security suite.
The other tests replace the output of single commands in ``linux-packages.json``.
"""

import pytest

from osism.utils.hardware.parse_packages import PackagesError, parse_packages

NOTHING_TO_DO = "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
UNREACHABLE = (
    "E: Failed to fetch http://192.0.2.1/ubuntu/dists/stable/InRelease  "
    "Could not connect to 192.0.2.1:80 (192.0.2.1), connection timed out"
)
LOCKED = (
    "E: Could not get lock /var/lib/apt/lists/lock. "
    "It is held by process 4711 (apt-get)"
)


def _ok(out):
    return {"rc": 0, "out": out, "err": ""}


@pytest.fixture
def document(load_fixture):
    return load_fixture("linux-packages.json")


def _upgrade(*lines, **counts):
    """Return a simulation from its lines, with the summary of the counts."""
    reinstalled = counts.get("reinstalled")
    downgraded = counts.get("downgraded")
    summary = (
        f"{counts.get('upgraded', 0)} upgraded, "
        f"{counts.get('installed', 0)} newly installed, "
        + (f"{reinstalled} reinstalled, " if reinstalled else "")
        + (f"{downgraded} downgraded, " if downgraded else "")
        + f"{counts.get('to_remove', 0)} to remove and "
        f"{counts.get('kept', 0)} not upgraded."
    )
    lists = [line for line in lines if not line.startswith(("Inst ", "Remv "))]
    steps = [line for line in lines if line.startswith(("Inst ", "Remv "))]
    return _ok("\n".join([*lists, summary, *steps]) + "\n")


REGULAR = "http://archive.ubuntu.com/ubuntu noble-updates/main"
SECURITY = "http://security.ubuntu.com/ubuntu noble-security/main"


def _versions(name, *versions):
    """Return a version table, from ``(marker, version, repository)`` tuples."""
    lines = [f"{name}:", "  Installed: x", "  Candidate: y", "  Version table:"]
    for marker, version, repository in versions:
        lines.append(f" {marker} {version} 500")
        lines.append(f"        500 {repository} amd64 Packages")
    return "\n".join(lines) + "\n"


def test_actions_counts_and_security(document):
    assert parse_packages(document) == {
        "reboot_required": True,
        "pending": 2,
        "pending_security": 1,
        "packages": [
            {
                "name": "containerd.io",
                "action": "keep",
                "installed": "2.4.2-1~ubuntu.24.04~noble",
                "candidate": "2.4.3-1~ubuntu.24.04~noble",
                "security": False,
            },
            {
                "name": "linux-image-6.8.0-163-generic",
                "action": "install",
                "installed": None,
                "candidate": "6.8.0-163.163",
                "security": False,
            },
            {
                "name": "linux-libc-dev",
                "action": "upgrade",
                "installed": "6.8.0-151.151",
                "candidate": "6.8.0-163.163",
                "security": True,
            },
            {
                "name": "python3-toml",
                "action": "remove",
                "installed": "0.10.2-1",
                "candidate": None,
                "security": False,
            },
        ],
    }


def test_capture_of_ubuntu_noble(load_fixture):
    result = parse_packages(load_fixture("linux-packages-noble.json"))

    assert [
        (p["name"], p["action"], p["installed"], p["candidate"], p["security"])
        for p in result["packages"]
    ] == [
        ("dpkg", "upgrade", "1.22.6ubuntu6.6", "1.22.6ubuntu6.7", True),
        ("libbrotli1", "remove", "1.1.0-2ubuntu0.1", None, False),
        ("libc-bin", "upgrade", "2.39-0ubuntu8.13", "2.39-0ubuntu8.14", True),
        ("libc6", "upgrade", "2.39-0ubuntu8.13", "2.39-0ubuntu8.14", True),
        # No longer required as well, and upgraded before it is removed
        ("libcurl4t64", "upgrade", "8.5.0-2ubuntu10.16", "8.5.0-2ubuntu10.18", True),
        ("libldap2", "remove", "2.6.10+dfsg-0ubuntu0.24.04.1", None, False),
        ("libnghttp2-14", "remove", "1.59.0-1ubuntu0.5", None, False),
        ("libpsl5t64", "remove", "0.21.2-1.1build1", None, False),
        ("librtmp1", "remove", "2.4+20151223.gitfa8646d.1-2build7", None, False),
        ("libsasl2-2", "remove", "2.1.28+dfsg1-5ubuntu3.2", None, False),
        ("libsasl2-modules-db", "remove", "2.1.28+dfsg1-5ubuntu3.2", None, False),
        ("libssh-4", "remove", "0.10.6-2ubuntu0.6", None, False),
        ("linux-image-6.8.0-163-generic", "install", None, "6.8.0-163.163", False),
        ("linux-image-virtual", "upgrade", "6.8.0-155.155", "6.8.0-163.163", False),
        ("linux-modules-6.8.0-163-generic", "install", None, "6.8.0-163.163", False),
        (
            "login",
            "upgrade",
            "1:4.13+dfsg1-4ubuntu3.2",
            "1:4.13+dfsg1-4ubuntu3.4",
            True,
        ),
        (
            "passwd",
            "upgrade",
            "1:4.13+dfsg1-4ubuntu3.2",
            "1:4.13+dfsg1-4ubuntu3.4",
            True,
        ),
        ("perl-base", "upgrade", "5.38.2-3.2ubuntu0.7", "5.38.2-3.2ubuntu0.9", True),
    ]
    assert (result["pending"], result["pending_security"]) == (10, 7)
    assert result["reboot_required"] is False


def test_nothing_to_upgrade(document):
    document["apt_upgrade"] = _ok(NOTHING_TO_DO)
    document["apt_versions"] = None
    document["reboot_required"] = False

    assert parse_packages(document) == {
        "reboot_required": False,
        "pending": 0,
        "pending_security": 0,
        "packages": [],
    }


def test_phased_update_is_not_pending(document):
    document["apt_upgrade"] = _ok(
        "The following upgrades have been deferred due to phasing:\n"
        "   linux-libc-dev (6.8.0-151.151 => 6.8.0-163.163)\n"
        "0 upgraded, 0 newly installed, 0 to remove and 1 not upgraded.\n"
    )

    result = parse_packages(document)

    assert [(p["name"], p["action"]) for p in result["packages"]] == [
        ("linux-libc-dev", "keep")
    ]
    assert (result["pending"], result["pending_security"]) == (0, 0)


def test_downgrade_fails_the_node(document):
    # With -y, apt refuses the whole upgrade, here and in the play
    document["apt_upgrade"] = {
        "rc": 100,
        "out": "The following packages will be DOWNGRADED:\n"
        "   docker-ce (5:29.1.0-1 => 5:28.5.2-1)\n"
        "0 upgraded, 0 newly installed, 1 downgraded, 0 to remove and 0 not upgraded.\n",
        "err": "E: Packages were downgraded and -y was used without --allow-downgrades.",
    }

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == (
        "apt-get dist-upgrade: E: Packages were downgraded and -y was used "
        "without --allow-downgrades."
    )


NOT_REQUIRED = (
    "The following package was automatically installed and is no longer required:"
)


def test_orphaned_package_with_an_upgrade_is_upgraded(document):
    # The play upgrades it first. The list shows the candidate.
    document["apt_upgrade"] = _upgrade(
        NOT_REQUIRED,
        "   libcurl4t64 (2)",
        "Use 'apt autoremove' to remove it.",
        "The following packages will be upgraded:",
        "   libcurl4t64 (1 => 2)",
        "Inst libcurl4t64 [1] (2 Ubuntu:24.04/noble-security [amd64])",
        upgraded=1,
    )
    document["apt_versions"] = _ok(
        _versions("libcurl4t64", ("   ", "2", SECURITY), ("***", "1", REGULAR))
    )

    result = parse_packages(document)

    assert result["packages"] == [
        {
            "name": "libcurl4t64",
            "action": "upgrade",
            "installed": "1",
            "candidate": "2",
            "security": True,
        }
    ]
    assert (result["pending"], result["pending_security"]) == (1, 1)


def test_removals_of_the_upgrade_and_after_it(document):
    # From apt 2.8.4. The summary only counts what the upgrade itself removes.
    document["apt_upgrade"] = _upgrade(
        "The following packages were automatically installed and are no longer "
        "required:",
        "   blocked (1)",
        "   plain (1)",
        "Use 'apt autoremove' to remove them.",
        "The following packages will be REMOVED:",
        "   old (1)",
        "The following packages have been kept back:",
        "   blocked (1 => 2)",
        "The following packages will be upgraded:",
        "   app (1 => 2)",
        "Remv old [1] [app:amd64 ]",
        "Inst app [1] (2 Ubuntu:24.04/noble-updates [amd64])",
        upgraded=1,
        to_remove=1,
        kept=1,
    )
    document["apt_versions"] = _ok(
        _versions("app", ("   ", "2", REGULAR), ("***", "1", REGULAR))
        + _versions("blocked", ("   ", "2", SECURITY), ("***", "1", REGULAR))
        + _versions("old", ("***", "1", REGULAR))
        + _versions("plain", ("***", "1", REGULAR))
    )

    result = parse_packages(document)

    # "blocked" stays behind in the upgrade, and the play removes it then
    assert [
        (p["name"], p["action"], p["installed"], p["candidate"], p["security"])
        for p in result["packages"]
    ] == [
        ("app", "upgrade", "1", "2", False),
        ("blocked", "remove", "1", None, False),
        ("old", "remove", "1", None, False),
        ("plain", "remove", "1", None, False),
    ]
    assert result["pending"] == 1


def test_temporary_removal_is_an_upgrade(document):
    document["apt_upgrade"] = _ok(
        "The following packages will be upgraded:\n"
        "   linux-libc-dev (6.8.0-151.151 => 6.8.0-163.163)\n"
        "1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
        "Remv linux-libc-dev [6.8.0-151.151]\n"
        "Inst linux-libc-dev [6.8.0-151.151] (6.8.0-163.163 Ubuntu:24.04/noble-updates [amd64])\n"
    )

    (package,) = parse_packages(document)["packages"]

    assert (package["action"], package["candidate"]) == ("upgrade", "6.8.0-163.163")


def test_security_is_unknown_without_a_security_suite(load_fixture):
    result = parse_packages(load_fixture("linux-packages-metalbox.json"))

    assert [(p["name"], p["action"], p["security"]) for p in result["packages"]] == [
        ("containerd.io", "keep", None),
        ("linux-libc-dev", "upgrade", None),
    ]
    assert result["pending"] == 1
    assert result["pending_security"] is None


def test_flat_repository_has_no_suite(document):
    # The path of a flat repository can end in -security, and is no suite
    document["apt_policy"] = _ok(
        " 100 /var/lib/dpkg/status\n"
        " 500 http://192.0.2.1/noble-security ./ Packages\n"
        " 500 http://metalbox/ubuntu-noble stable/main amd64 Packages\n"
    )

    assert parse_packages(document)["pending_security"] is None


@pytest.mark.parametrize(
    "versions,expected",
    [
        # The candidate itself comes from the security suite
        ([("   ", "2", "s"), ("***", "1", "u")], True),
        # A newer regular update replaced the security update
        ([("   ", "3", "u"), ("   ", "2", "s"), ("***", "1", "u")], True),
        # The node already has the security update
        ([("   ", "2", "u"), ("***", "1", "s")], False),
        ([("   ", "2", "u"), ("***", "1", "u"), ("   ", "0", "s")], False),
        # A security update newer than the candidate, for example under a pin
        ([("   ", "3", "s"), ("   ", "2", "u"), ("***", "1", "u")], False),
    ],
)
def test_security_counts_from_the_candidate_to_the_installed_version(
    document, versions, expected
):
    suites = {
        "s": "http://security.ubuntu.com/ubuntu noble-security/main",
        "u": "http://archive.ubuntu.com/ubuntu noble-updates/main",
    }
    candidate = "3" if len(versions) == 3 and versions[1][2] == "s" else "2"
    document["apt_upgrade"] = _ok(
        "1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
        f"Inst curl [1] ({candidate} Ubuntu:24.04/noble-updates [amd64])\n"
    )
    document["apt_versions"] = _ok(
        _versions("curl", *((mark, v, suites[suite]) for mark, v, suite in versions))
    )

    (package,) = parse_packages(document)["packages"]

    assert package["security"] is expected


@pytest.mark.parametrize(
    "versions,expected",
    [
        ([("2", REGULAR), ("1", SECURITY)], False),
        ([("2", SECURITY), ("1", REGULAR)], True),
        # A security update newer than the candidate, for example under a pin
        ([("3", SECURITY), ("2", REGULAR)], False),
    ],
)
def test_security_of_a_new_package_is_that_of_the_candidate(
    document, versions, expected
):
    document["apt_upgrade"] = _upgrade(
        "Inst curl (2 Ubuntu:24.04/noble-updates [amd64])", installed=1
    )
    document["apt_versions"] = _ok(
        _versions("curl", *(("   ", version, suite) for version, suite in versions))
    )

    result = parse_packages(document)

    (package,) = result["packages"]
    assert (package["action"], package["security"]) == ("install", expected)
    assert result["pending_security"] == int(expected)


def test_foreign_architecture_keeps_its_own_version_table(document):
    document["apt_upgrade"] = _ok(
        "The following packages will be upgraded:\n"
        "   libc6 (1 => 2)\n"
        "   libc6:i386 (1 => 2)\n"
        "2 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
        "Inst libc6 [1] (2 Ubuntu:24.04/noble-updates [amd64]) [libc6:i386 ]\n"
        "Inst libc6:i386 [1] (2 Ubuntu:24.04/noble-security [i386])\n"
    )
    document["apt_versions"] = _ok(
        _versions(
            "libc6",
            ("   ", "2", "http://archive.ubuntu.com/ubuntu noble-updates/main"),
            ("***", "1", "http://archive.ubuntu.com/ubuntu noble/main"),
        )
        + _versions(
            "libc6:i386",
            ("   ", "2", "http://security.ubuntu.com/ubuntu noble-security/main"),
            ("***", "1", "http://archive.ubuntu.com/ubuntu noble/main"),
        )
    )

    result = parse_packages(document)

    assert [(p["name"], p["security"]) for p in result["packages"]] == [
        ("libc6", False),
        ("libc6:i386", True),
    ]


def test_missing_summary_line(document):
    document["apt_upgrade"] = _ok("Reading package lists...\n")

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == "apt-get dist-upgrade: no summary line"


def test_summary_line_must_match(document):
    # What a later version of apt could print
    text = document["apt_upgrade"]["out"]
    document["apt_upgrade"]["out"] = text.replace(
        "The following packages have been kept back:", "Not upgrading:"
    )
    assert document["apt_upgrade"]["out"] != text

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert (
        str(error.value)
        == "apt-get dist-upgrade: summary line does not match the listed packages"
    )


INSTALLED = "Inst curl [1] (2 Ubuntu:24.04/noble-updates [amd64])"
NEW = "Inst curl (2 Ubuntu:24.04/noble-updates [amd64])"


@pytest.mark.parametrize(
    "line,counts",
    [
        # The sum of the pending packages is right in these
        (INSTALLED, {"downgraded": 1}),
        (INSTALLED, {"installed": 1}),
        (NEW, {"upgraded": 1}),
        (NEW, {"reinstalled": 1}),
        # Packages the parser did not see at all
        (INSTALLED, {"upgraded": 1, "downgraded": 1}),
        (INSTALLED, {"upgraded": 1, "installed": 1}),
        (NEW, {"installed": 1, "upgraded": 1}),
    ],
)
def test_every_action_must_match_its_own_number(document, line, counts):
    document["apt_upgrade"] = _upgrade(line, **counts)

    with pytest.raises(PackagesError, match="summary line does not match"):
        parse_packages(document)


def test_reinstallation_counts_as_an_upgrade(document):
    document["apt_upgrade"] = _upgrade(
        "Inst curl [1] (1 Ubuntu:24.04/noble-updates [amd64])", reinstalled=1
    )
    document["apt_versions"] = _ok(_versions("curl", ("***", "1", SECURITY)))

    result = parse_packages(document)

    (package,) = result["packages"]
    assert (package["action"], package["security"]) == ("upgrade", False)
    assert result["pending"] == 1


@pytest.mark.parametrize(
    "lines,counts,versions",
    [
        pytest.param(
            [INSTALLED],
            {"upgraded": 1},
            [("***", "2", SECURITY), ("   ", "1", REGULAR)],
            id="upgraded",
        ),
        pytest.param(
            [INSTALLED],
            {"upgraded": 1},
            [("   ", "2", SECURITY), ("   ", "1", REGULAR)],
            id="removed",
        ),
        pytest.param([NEW], {"installed": 1}, [("***", "2", SECURITY)], id="installed"),
        pytest.param(
            [
                "The following packages have been kept back:",
                "   curl (1 => 2)",
            ],
            {"kept": 1},
            [("***", "2", SECURITY), ("   ", "1", REGULAR)],
            id="kept",
        ),
        pytest.param(
            [
                NOT_REQUIRED,
                "   curl (1)",
                "The following packages have been kept back:",
                "   curl (1 => 2)",
            ],
            {"kept": 1},
            [("***", "2", SECURITY), ("   ", "1", REGULAR)],
            id="not-required-kept",
        ),
        pytest.param(
            [NOT_REQUIRED, "   curl (2)"],
            {},
            [("   ", "2", REGULAR)],
            id="not-required",
        ),
    ],
)
@pytest.mark.parametrize("fixture", ["linux-packages", "linux-packages-metalbox"])
def test_packages_changed_after_the_simulation(
    load_fixture, fixture, lines, counts, versions
):
    document = load_fixture(f"{fixture}.json")
    document["apt_upgrade"] = _upgrade(*lines, **counts)
    document["apt_versions"] = _ok(_versions("curl", *versions))

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == "apt-cache policy: curl changed after the simulation"


def test_no_package_index(document):
    document["apt_upgrade"] = _ok(NOTHING_TO_DO)
    document["apt_policy"] = _ok(
        "Package files:\n 100 /var/lib/dpkg/status\n     release a=now\n"
    )

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == "apt has no package index"


@pytest.mark.parametrize(
    "name",
    [
        "containerd.io",
        "linux-image-6.8.0-163-generic",
        "linux-libc-dev",
        "python3-toml",
    ],
)
def test_missing_version_table(document, name):
    text = document["apt_versions"]["out"]
    document["apt_versions"]["out"] = text.replace(f"{name}:\n", "other:\n")
    assert document["apt_versions"]["out"] != text

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == f"apt-cache policy: no versions of {name}"


def test_missing_simulation(document):
    # A run with --no-refresh does not collect this one
    del document["apt_update"]
    assert parse_packages(document)["pending"] == 2

    del document["apt_upgrade"]
    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == "apt-get dist-upgrade: not collected"


@pytest.mark.parametrize(
    "key,rc,stderr,message",
    [
        pytest.param(
            "apt_update",
            100,
            f"{UNREACHABLE}\nE: Some index files failed to download. "
            "They have been ignored, or old ones used instead.",
            f"apt-get update: {UNREACHABLE}",
            id="unreachable",
        ),
        pytest.param(
            "apt_update",
            100,
            f"{LOCKED}\nE: Unable to lock directory /var/lib/apt/lists/",
            f"apt-get update: {LOCKED}",
            id="locked",
        ),
        pytest.param(
            "apt_update", 124, "timeout", "apt-get update: timeout", id="timeout"
        ),
        pytest.param(
            "apt_upgrade",
            100,
            "E: Unmet dependencies. Try 'apt --fix-broken install' with no "
            "packages (or specify a solution).",
            "apt-get dist-upgrade: E: Unmet dependencies. Try 'apt --fix-broken "
            "install' with no packages (or specify a solution).",
            id="broken",
        ),
        pytest.param(
            "apt_policy", 124, "timeout", "apt-cache policy: timeout", id="policy"
        ),
        pytest.param(
            "apt_versions", 124, "timeout", "apt-cache policy: timeout", id="versions"
        ),
        # env reports the missing command, its exit code is 127
        pytest.param(
            "apt_upgrade",
            127,
            "env: 'apt-get': No such file or directory",
            "apt-get dist-upgrade: env: 'apt-get': No such file or directory",
            id="missing",
        ),
        pytest.param(
            "apt_upgrade", 1, "", "apt-get dist-upgrade: exit code 1", id="silent"
        ),
    ],
)
def test_failed_command(document, key, rc, stderr, message):
    document[key] = {"rc": rc, "out": "", "err": stderr}

    with pytest.raises(PackagesError) as error:
        parse_packages(document)

    assert str(error.value) == message
