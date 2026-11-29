# SPDX-License-Identifier: Apache-2.0

"""Validate a node against Ironic's Redfish interoperability profile.

The DMTF Redfish-Interop-Validator does the evaluation. Version 3.0.5 has no
public result interface, so this module reads the private attributes its own
report module reads. See docs/redfish-profile-validation.md for what to
re-check when the pin moves.
"""

from collections import Counter, defaultdict
import contextlib
import importlib.metadata
import io
import logging
import os
import re
import time

from loguru import logger
import urllib3

from osism import settings
from osism.tasks.conductor.utils import get_redfish_access

SERVICE_ROOT = "/redfish/v1/"

# ServiceRoot properties linking the subtrees that hold the resource types of
# the profile. "Tasks" links the TaskService.
PROFILE_SUBTREES = (
    "Systems",
    "Chassis",
    "Managers",
    "SessionService",
    "Tasks",
    "UpdateService",
)


class _DebugLogWriter(io.TextIOBase):
    """Forward the progress the validator prints to the debug log."""

    def write(self, text):
        for line in text.splitlines():
            if line.strip():
                logger.debug(line)
        return len(text)


def new_result(hostname, full):
    """Return the result of a validation that has no outcome yet."""
    return {
        "hostname": hostname,
        "address": None,
        "profile": None,
        "validator_version": None,
        "scope": "full" if full else "profile",
        "service": None,
        "result": None,
        "summary": {"pass": 0, "warn": 0, "fail": 0, "skip": 0},
        "requirements": [],
        "unreadable": [],
        "error": None,
    }


def validate_profile(hostname, full=False):
    """Validate a node against the profile at REDFISH_INTEROP_PROFILE_PATH.

    Reads the service root and the subtrees the profile covers, or with
    ``full`` the whole service. Never raises: every outcome, including a
    validation that could not run, is the returned JSON-serializable
    dictionary, whose ``result`` is PASS, FAIL, INCOMPLETE or ERROR.
    """
    result = new_result(hostname, full)

    if not hostname:
        return _error(result, "No hostname given")

    try:
        with contextlib.redirect_stdout(_DebugLogWriter()):
            return _validate(result, hostname, full)
    except Exception as exc:
        return _error(
            result, f"Validation of {hostname} aborted: {type(exc).__name__}: {exc}"
        )


def _error(result, message):
    logger.error(message)
    result.update(result="ERROR", error=message)
    return result


def _validate(result, hostname, full):
    base_url, username, password = get_redfish_access(hostname)
    result["address"] = base_url
    if not username or not password:
        return _error(result, f"No Redfish credentials found for {hostname}")

    # Imported here because CLI processes import osism.tasks.conductor to
    # dispatch tasks and must not pay for the validator
    from redfish.rest.v1 import SessionCreationError
    from redfish_interop_validator import profile
    from redfish_interop_validator.system_under_test import SystemUnderTest

    result["validator_version"] = importlib.metadata.version(
        "redfish_interop_validator"
    )

    # The validator keeps loaded profiles, and in them the URIs found on the
    # previous node, in module state. Without the reset, a later run in this
    # worker process reports a missing mandatory resource as found.
    profile._parsed_profiles.clear()
    profile._use_case_id_counter = 0
    profile_path = settings.REDFISH_INTEROP_PROFILE_PATH
    try:
        profile.load_profile(*os.path.split(profile_path))
    except Exception as exc:
        return _error(result, f"Could not load profile {profile_path}: {exc}")
    profile_name = profile.get_profile_name()
    result["profile"] = profile_name

    logger.info(
        f"Validating {hostname} at {base_url} against {profile_name}, "
        f"scope: {result['scope']}"
    )
    start_time = time.monotonic()

    # The client logs the response to the login request at INFO level, and a
    # service may echo the password there
    logging.getLogger("redfish.rest.v1").setLevel(logging.WARNING)
    urllib3.disable_warnings()

    def connect(authtype):
        return SystemUnderTest(
            base_url,
            username,
            password,
            settings.REDFISH_TIMEOUT,
            authtype,
            None,  # http_proxy
            None,  # https_proxy
            None,  # mockup
            ["LogEntry", "20"],  # collection_limits, default of the validator CLI
            not full,  # no_oem
        )

    try:
        try:
            sut = connect("Session")
        except SessionCreationError:
            sut = connect("Basic")
    except Exception as exc:
        return _error(
            result,
            f"Could not connect to Redfish service at {base_url}: "
            f"{type(exc).__name__}: {exc}",
        )

    try:
        _traverse(sut, full)
    finally:
        sut.logout()

    requirements = _collect_requirements(sut, profile_name)
    counts = Counter(row["result"] for row in requirements)
    unreadable = _collect_unreadable(sut)
    if counts["FAIL"]:
        verdict = "FAIL"
    elif unreadable:
        # The validator adds no rows for these resources, so the rows do not
        # show that their requirements were not checked
        verdict = "INCOMPLETE"
    else:
        verdict = "PASS"
    result.update(
        service={
            "product": sut.product,
            "manufacturer": sut.manufacturer,
            "model": sut.model,
            "firmware_version": sut.firmware_version,
        },
        result=verdict,
        summary={name: counts[name.upper()] for name in result["summary"]},
        requirements=requirements,
        unreadable=unreadable,
    )

    summary = ", ".join(f"{name}: {n}" for name, n in result["summary"].items())
    logger.info(
        f"Validation of {hostname} finished: {result['result']} ({summary}), "
        f"{len(sut._resources)} resources read in "
        f"{time.monotonic() - start_time:.1f} seconds"
    )
    return result


def _traverse(sut, full):
    if full:
        sut.validate(None, SERVICE_ROOT, SERVICE_ROOT)
    else:
        sut.validate("Single", SERVICE_ROOT, SERVICE_ROOT)
        # Not sut.service_root: that one was read before the login, and is an
        # error payload if the service wants credentials for it
        service_root = sut.get_resource_data(SERVICE_ROOT)
        for name in PROFILE_SUBTREES:
            link = service_root.get(name)
            if isinstance(link, dict) and isinstance(link.get("@odata.id"), str):
                start = link["@odata.id"].rstrip("/")
                sut.validate("Tree", start, start)
    sut.apply_global_checks()


def _collect_requirements(sut, profile_name):
    """Return one row per profile requirement, aggregated over all resources."""
    # The same for every message because the profile defines no use cases
    suffix = f"; Profile: {profile_name}, Use Case: Default"
    rows = defaultdict(list)

    def add(resource, uri, path, outcome):
        # Array indexes are not part of the requirement
        requirement = re.sub(r"/\d+", "", path)
        rows[(resource, requirement)].append(
            {
                "uri": uri,
                "property": path,
                "result": outcome["Result"],
                "value": outcome.get("Value"),
                "message": outcome["Message"].replace(suffix, ""),
            }
        )

    for resource, outcome in sut._service_resource_results["Results"].items():
        add(resource, None, "", outcome)
    for uri, data in sut._resources.items():
        resource = sut.get_resource_type(uri)[0] or "Unknown"
        for path, outcome in data["Results"].items():
            add(resource, uri, path, outcome)

    requirements = []
    for (resource, requirement), instances in sorted(rows.items()):
        # The validator orders its results SKIP < PASS < WARN < FAIL
        worst = max(instance["result"] for instance in instances)
        for instance in instances:
            instance["result"] = instance["result"].name
        requirements.append(
            {
                "resource": resource,
                "requirement": requirement,
                "result": worst.name,
                "instances": instances,
            }
        )
    return requirements


def _collect_unreadable(sut):
    """Return the resources the service failed to serve in a usable form."""
    from redfish_interop_validator.validate import validate_response

    unreadable = []
    for uri, data in sut._resources.items():
        exc = data["Exception"]
        # The client returns an empty object for an empty body, and the
        # validator accepts it as a response but then skips the resource
        if exc is None and validate_response(data):
            continue

        error = None
        if exc is not None:
            # RetriesExhaustedError, raised on a timeout, has no message
            error = str(exc) or type(exc).__name__
        elif data["StatusCode"] == 200:
            error = "Response body is empty or not a JSON object"
        unreadable.append({"uri": uri, "status": data["StatusCode"], "error": error})
    return unreadable
