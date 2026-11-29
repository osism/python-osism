# SPDX-License-Identifier: Apache-2.0

"""Tests of ``validate_profile`` against the real validator package.

Only the HTTP client is replaced. ``validate_profile`` relies on private
attributes and module state of the validator, so an upgrade that moves these
internals has to fail here.
"""

import copy
import hashlib
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from redfish.rest.v1 import (
    InvalidCredentialsError,
    JsonDecodingError,
    RetriesExhaustedError,
    ServerDownOrUnreachableError,
    SessionCreationError,
)
from redfish_interop_validator import profile
from redfish_interop_validator.system_under_test import SystemUnderTest

from osism import settings
from osism.tasks.conductor import redfish_profile

PROFILE_PATH = (
    Path(__file__).resolve().parents[4]
    / "files"
    / "redfish-profiles"
    / "OpenStackIronicProfile.v1_2_0.json"
)
PROFILE_NAME = "OpenStackIronicProfile (v1.2.0)"
ADDRESS = "https://192.0.2.10"
PASSWORD = "s3cret-Passw0rd"

ROOT = "/redfish/v1/"
SYSTEMS = "/redfish/v1/Systems"
SYSTEM = "/redfish/v1/Systems/1"
SECOND_SYSTEM = "/redfish/v1/Systems/2"
VIRTUAL_MEDIA = "/redfish/v1/Systems/1/VirtualMedia"
CD = "/redfish/v1/Systems/1/VirtualMedia/Cd"
MANAGERS = "/redfish/v1/Managers"
MANAGER = "/redfish/v1/Managers/1"
TASKS = "/redfish/v1/TaskService"
JSON_SCHEMAS = "/redfish/v1/JsonSchemas"
ACCOUNT_SERVICE = "/redfish/v1/AccountService"
OEM = "/redfish/v1/Systems/1/Oem/Example"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FakeResponse:
    """The part of a client response the validator reads.

    A payload that is an exception is raised when the body is parsed, as the
    real client does for malformed JSON.
    """

    def __init__(self, payload, status=200):
        self.status = status
        self._payload = payload

    @property
    def dict(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        # A new object on every read, as in the real client: the validator
        # modifies the payloads it reads
        return copy.deepcopy(self._payload)

    def getheader(self, name):
        return None


def _link(uri):
    return {"@odata.id": uri}


def _collection(uri, resource_type, *members):
    return {
        "@odata.id": uri,
        "@odata.type": f"#{resource_type}.{resource_type}",
        "Members": [_link(member) for member in members],
    }


def _conforming_service():
    """Return a minimal service as a dictionary of URI to payload.

    It holds the four mandatory resources of the profile, and a manager and a
    task service.
    """
    return {
        ROOT: {
            "@odata.id": ROOT,
            "@odata.type": "#ServiceRoot.v1_15_0.ServiceRoot",
            "Product": "Example BMC",
            "Systems": _link(SYSTEMS),
            "Managers": _link(MANAGERS),
            "Tasks": _link(TASKS),
            "JsonSchemas": _link(JSON_SCHEMAS),
            "AccountService": _link(ACCOUNT_SERVICE),
        },
        SYSTEMS: _collection(SYSTEMS, "ComputerSystemCollection", SYSTEM),
        SYSTEM: {
            "@odata.id": SYSTEM,
            "@odata.type": "#ComputerSystem.v1_20_0.ComputerSystem",
            "BiosVersion": "1.0",
            "PowerState": "On",
            "Boot": {
                "BootSourceOverrideEnabled": "Disabled",
                "BootSourceOverrideMode": "UEFI",
                "BootSourceOverrideTarget": "Hdd",
            },
            "Links": {"ManagedBy": [_link(MANAGER)]},
            "VirtualMedia": _link(VIRTUAL_MEDIA),
            "Oem": {"Example": _link(OEM)},
            "Actions": {"#ComputerSystem.Reset": {"target": f"{SYSTEM}/Reset"}},
        },
        OEM: {"@odata.id": OEM, "@odata.type": "#ExampleOem.v1_0_0.ExampleOem"},
        VIRTUAL_MEDIA: _collection(VIRTUAL_MEDIA, "VirtualMediaCollection", CD),
        CD: {
            "@odata.id": CD,
            "@odata.type": "#VirtualMedia.v1_6_0.VirtualMedia",
            "Image": None,
            "Inserted": False,
            "MediaTypes": ["CD"],
            "WriteProtected": True,
            "Actions": {
                "#VirtualMedia.EjectMedia": {"target": f"{CD}/Eject"},
                "#VirtualMedia.InsertMedia": {"target": f"{CD}/Insert"},
            },
        },
        MANAGERS: _collection(MANAGERS, "ManagerCollection", MANAGER),
        MANAGER: {
            "@odata.id": MANAGER,
            "@odata.type": "#Manager.v1_15_0.Manager",
            "Manufacturer": "Example Inc.",
            "Model": "X1",
            "FirmwareVersion": "1.2.3",
        },
        TASKS: {
            "@odata.id": TASKS,
            "@odata.type": "#TaskService.v1_2_0.TaskService",
        },
        JSON_SCHEMAS: _collection(JSON_SCHEMAS, "JsonSchemaFileCollection"),
        ACCOUNT_SERVICE: {
            "@odata.id": ACCOUNT_SERVICE,
            "@odata.type": "#AccountService.v1_13_0.AccountService",
        },
    }


def _service_without_power_state():
    service = _conforming_service()
    del service[SYSTEM]["PowerState"]
    return service


def _service_without_virtual_media():
    service = _conforming_service()
    del service[SYSTEM]["VirtualMedia"]
    del service[VIRTUAL_MEDIA]
    del service[CD]
    return service


def _service_with_second_system(response):
    service = _conforming_service()
    service[SYSTEMS]["Members"].append(_link(SECOND_SYSTEM))
    service[SECOND_SYSTEM] = response
    return service


def _make_client(service):
    """Return a client serving ``service``.

    A value of ``service`` is a payload, a response, or an exception to raise.
    """

    def get(uri):
        response = service.get(uri, FakeResponse({}, status=404))
        if isinstance(response, Exception):
            raise response
        if not isinstance(response, FakeResponse):
            response = FakeResponse(response)
        return response

    client = MagicMock()
    client.get.side_effect = get
    client.root_resp = get(ROOT)
    return client


def _requested(client):
    return [call.args[0] for call in client.get.call_args_list]


def _rows(result):
    rows = {
        (row["resource"], row["requirement"]): row for row in result["requirements"]
    }
    assert len(rows) == len(result["requirements"])
    return rows


def _messages(records, level):
    return [record["message"] for record in records if record["level"] == level]


@pytest.fixture(autouse=True)
def access(mocker, monkeypatch):
    """Point the settings at the vendored profile and resolve every node."""
    monkeypatch.setattr(settings, "REDFISH_INTEROP_PROFILE_PATH", str(PROFILE_PATH))
    return mocker.patch.object(
        redfish_profile,
        "get_redfish_access",
        return_value=(ADDRESS, "admin", PASSWORD),
    )


@pytest.fixture
def client_factory(mocker):
    """Replace the function the validator creates its HTTP client with."""
    return mocker.patch(
        "redfish_interop_validator.system_under_test.redfish.redfish_client"
    )


@pytest.fixture
def validate(client_factory):
    """Return a function that validates a service and returns result and client."""

    def _validate(service, full=False):
        client = _make_client(service)
        client_factory.side_effect = [client]
        return redfish_profile.validate_profile("node-1", full), client

    return _validate


# ---------------------------------------------------------------------------
# Vendored profile
# ---------------------------------------------------------------------------


def test_vendored_profile_is_accepted_by_the_validator():
    profile._parsed_profiles.clear()
    profile.load_profile(str(PROFILE_PATH.parent), PROFILE_PATH.name)

    assert profile.get_profile_name() == PROFILE_NAME


def test_vendored_profile_is_unmodified():
    assert hashlib.sha256(PROFILE_PATH.read_bytes()).hexdigest() == (
        "161f5f296dde04ce7eea5bc0a16eeb26d03a68936dda377aefac71c2ed22ddc8"
    )


# ---------------------------------------------------------------------------
# Requirements
# ---------------------------------------------------------------------------


def test_conforming_service_passes(validate):
    result, _ = validate(_conforming_service())

    rows = _rows(result)
    resources = json.loads(PROFILE_PATH.read_text())["Resources"]
    assert result["result"] == "PASS"
    assert result["error"] is None
    assert rows[("ComputerSystem", "/PowerState")] == {
        "resource": "ComputerSystem",
        "requirement": "/PowerState",
        "result": "PASS",
        "instances": [
            {
                "uri": SYSTEM,
                "property": "/PowerState",
                "result": "PASS",
                "value": "On",
                "message": "Property present",
            }
        ],
    }
    assert len(resources) == 22
    assert {(name, "") for name in resources} <= rows.keys()


def test_result_describes_the_run(validate):
    result, _ = validate(_conforming_service())

    assert result["hostname"] == "node-1"
    assert result["address"] == ADDRESS
    assert result["profile"] == PROFILE_NAME
    assert result["validator_version"] == "3.0.5"
    assert result["scope"] == "profile"
    assert result["service"] == {
        "product": "Example BMC",
        "manufacturer": "Example Inc.",
        "model": "X1",
        "firmware_version": "1.2.3",
    }
    assert result["unreadable"] == []

    keys = [(row["resource"], row["requirement"]) for row in result["requirements"]]
    assert keys == sorted(keys)
    results = [row["result"] for row in result["requirements"]]
    assert result["summary"] == {
        name: results.count(name.upper()) for name in ("pass", "warn", "fail", "skip")
    }


def test_missing_mandatory_property_fails(validate):
    result, _ = validate(_service_without_power_state())

    row = _rows(result)[("ComputerSystem", "/PowerState")]
    assert result["result"] == "FAIL"
    assert row["result"] == "FAIL"
    assert row["instances"][0]["message"].startswith("Read Requirement Error")


def test_missing_mandatory_resource_fails(validate):
    result, _ = validate(_service_without_virtual_media())

    row = _rows(result)[("VirtualMedia", "")]
    assert result["result"] == "FAIL"
    assert row["result"] == "FAIL"
    assert row["instances"] == [
        {
            "uri": None,
            "property": "",
            "result": "FAIL",
            "value": None,
            "message": "Required Resource Error: Resource not found",
        }
    ]


def test_missing_recommended_property_is_skipped(validate):
    service = _conforming_service()
    del service[SYSTEM]["BiosVersion"]

    result, _ = validate(service)

    assert _rows(result)[("ComputerSystem", "/BiosVersion")]["result"] == "SKIP"
    assert result["result"] == "PASS"


def test_row_takes_the_worst_result_of_its_instances(validate):
    second_system = f"{SYSTEMS}/2"
    service = _conforming_service()
    service[SYSTEMS]["Members"].append(_link(second_system))
    service[second_system] = {**service[SYSTEM], "@odata.id": second_system}
    del service[second_system]["PowerState"]

    result, _ = validate(service)

    row = _rows(result)[("ComputerSystem", "/PowerState")]
    assert row["result"] == "FAIL"
    assert {i["uri"]: i["result"] for i in row["instances"]} == {
        SYSTEM: "PASS",
        second_system: "FAIL",
    }


def test_array_indexes_are_folded_into_one_row(validate):
    chassis = "/redfish/v1/Chassis"
    power = f"{chassis}/1/Power"
    service = _conforming_service()
    service[ROOT]["Chassis"] = _link(chassis)
    service[chassis] = _collection(chassis, "ChassisCollection", f"{chassis}/1")
    service[f"{chassis}/1"] = {
        "@odata.id": f"{chassis}/1",
        "@odata.type": "#Chassis.v1_20_0.Chassis",
        "Power": _link(power),
    }
    service[power] = {
        "@odata.id": power,
        "@odata.type": "#Power.v1_7_0.Power",
        "PowerSupplies": [{"Name": "PSU 1"}, {"Name": "PSU 2"}],
    }

    result, _ = validate(service)

    power_rows = [row for row in result["requirements"] if row["resource"] == "Power"]
    properties = {i["property"] for row in power_rows for i in row["instances"]}
    assert any(path.startswith("/PowerSupplies/0/") for path in properties)
    assert any(path.startswith("/PowerSupplies/1/") for path in properties)
    for row in power_rows:
        assert "/0" not in row["requirement"]
        assert "/1" not in row["requirement"]
        if row["requirement"].startswith("/PowerSupplies/"):
            assert len(row["instances"]) == 2


@pytest.mark.parametrize(
    "service", [_service_without_power_state(), _service_without_virtual_media()]
)
def test_messages_do_not_name_the_profile(validate, service):
    result, _ = validate(service)

    messages = [i["message"] for r in result["requirements"] for i in r["instances"]]
    assert messages
    assert not any("; Profile: " in message for message in messages)


def test_run_does_not_see_resources_of_the_previous_run(validate):
    first, _ = validate(_conforming_service())
    second, _ = validate(_service_without_virtual_media())

    assert _rows(first)[("VirtualMedia", "")]["result"] == "PASS"
    assert _rows(second)[("VirtualMedia", "")]["result"] == "FAIL"


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("full", [False, True])
def test_only_full_scope_leaves_the_profile_subtrees(validate, full):
    result, client = validate(_conforming_service(), full)

    requested = _requested(client)
    assert result["scope"] == ("full" if full else "profile")
    assert (JSON_SCHEMAS in requested) is full
    assert (ACCOUNT_SERVICE in requested) is full


@pytest.mark.parametrize("full", [False, True])
def test_only_full_scope_follows_oem_links(validate, full):
    _, client = validate(_conforming_service(), full)

    assert (OEM in _requested(client)) is full


def test_missing_subtree_is_skipped(validate):
    service = _conforming_service()
    del service[ROOT]["Tasks"]

    result, _ = validate(service)

    assert result["error"] is None
    assert _rows(result)[("TaskService", "")]["result"] == "SKIP"


def test_root_rejected_before_login_still_walks_subtrees(client_factory):
    client = _make_client(_conforming_service())
    client.root_resp = FakeResponse({"error": {}}, status=401)
    client_factory.side_effect = [client]

    result = redfish_profile.validate_profile("node-1")

    assert result["result"] == "PASS"
    assert SYSTEM in _requested(client)


# ---------------------------------------------------------------------------
# Validations that cannot run
# ---------------------------------------------------------------------------


def _assert_error(result, error):
    assert result["result"] == "ERROR"
    assert result["error"] == error
    assert result["requirements"] == []
    assert result["unreadable"] == []
    assert result["summary"] == {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    assert result["service"] is None


def test_empty_hostname_returns_error(access, client_factory):
    result = redfish_profile.validate_profile("")

    _assert_error(result, "No hostname given")
    assert result["address"] is None
    access.assert_not_called()
    client_factory.assert_not_called()


def test_missing_credentials_return_error(access, client_factory):
    access.return_value = (ADDRESS, None, None)

    result = redfish_profile.validate_profile("node-1")

    _assert_error(result, "No Redfish credentials found for node-1")
    assert result["address"] == ADDRESS
    assert result["profile"] is None
    client_factory.assert_not_called()


def test_missing_profile_returns_error(client_factory, monkeypatch, tmp_path):
    path = str(tmp_path / "missing.json")
    monkeypatch.setattr(settings, "REDFISH_INTEROP_PROFILE_PATH", path)

    result = redfish_profile.validate_profile("node-1")

    assert result["result"] == "ERROR"
    assert result["error"].startswith(f"Could not load profile {path}: ")
    client_factory.assert_not_called()


def test_failed_session_creation_falls_back_to_basic(client_factory):
    session_client = _make_client(_conforming_service())
    session_client.login.side_effect = SessionCreationError("no sessions left")
    basic_client = _make_client(_conforming_service())
    client_factory.side_effect = [session_client, basic_client]

    result = redfish_profile.validate_profile("node-1")

    session_client.login.assert_called_once_with(auth="session")
    basic_client.login.assert_called_once_with(auth="basic")
    assert result["result"] == "PASS"


def test_invalid_credentials_are_not_retried(client_factory):
    client = _make_client(_conforming_service())
    client.login.side_effect = InvalidCredentialsError("HTTP 401")
    client_factory.side_effect = [client]

    result = redfish_profile.validate_profile("node-1")

    _assert_error(
        result,
        f"Could not connect to Redfish service at {ADDRESS}: "
        "InvalidCredentialsError: HTTP 401",
    )
    client.login.assert_called_once_with(auth="session")


@pytest.mark.parametrize(
    "exc", [ServerDownOrUnreachableError("HTTP 503"), RetriesExhaustedError()]
)
def test_unreachable_service_returns_error(client_factory, exc):
    client_factory.side_effect = exc

    result = redfish_profile.validate_profile("node-1")

    _assert_error(
        result,
        f"Could not connect to Redfish service at {ADDRESS}: "
        f"{type(exc).__name__}: {exc}",
    )


def test_aborted_validation_returns_error_and_logs_out(validate, mocker):
    mocker.patch.object(
        SystemUnderTest, "apply_global_checks", side_effect=RuntimeError("boom")
    )

    result, client = validate(_conforming_service())

    _assert_error(result, "Validation of node-1 aborted: RuntimeError: boom")
    client.logout.assert_called_once_with()


@pytest.mark.parametrize("body", [[], "text"])
def test_root_that_is_not_an_object_returns_error(client_factory, body):
    service = _conforming_service()
    client = _make_client(service)
    # Only after the login, which reads the root as well
    service[ROOT] = FakeResponse(body)
    client_factory.side_effect = [client]

    result = redfish_profile.validate_profile("node-1")

    _assert_error(
        result,
        "Validation of node-1 aborted: AttributeError: "
        f"'{type(body).__name__}' object has no attribute 'get'",
    )
    client.logout.assert_called_once_with()


def test_unexpected_error_returns_error_result(access, client_factory):
    access.side_effect = RuntimeError("boom")

    result = redfish_profile.validate_profile("node-1")

    _assert_error(result, "Validation of node-1 aborted: RuntimeError: boom")
    client_factory.assert_not_called()


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def test_logs_out_once(validate):
    _, client = validate(_conforming_service())

    client.logout.assert_called_once_with()


@pytest.mark.parametrize("full", [False, True])
def test_sends_only_read_requests(validate, full):
    _, client = validate(_conforming_service(), full)

    assert {call[0] for call in client.method_calls} == {"login", "get", "logout"}


def test_unreadable_lists_http_errors(validate):
    service = _conforming_service()
    service[MANAGER] = FakeResponse({}, status=500)

    result, _ = validate(service)

    assert result["result"] != "ERROR"
    assert result["unreadable"] == [{"uri": MANAGER, "status": 500, "error": None}]


@pytest.mark.parametrize(
    "exc, error",
    [
        (ValueError("invalid response"), "invalid response"),
        (RetriesExhaustedError(), "RetriesExhaustedError"),
    ],
)
def test_unreadable_names_exception_without_message(validate, exc, error):
    service = _conforming_service()
    service[MANAGER] = exc

    result, _ = validate(service)

    assert result["result"] != "ERROR"
    assert result["unreadable"] == [{"uri": MANAGER, "status": None, "error": error}]


# The client returns an empty object for an empty body
@pytest.mark.parametrize("body", [JsonDecodingError("invalid"), [], "text", None, {}])
def test_unreadable_lists_unusable_bodies(validate, body):
    service = _conforming_service()
    service[MANAGER] = FakeResponse(body)

    result, _ = validate(service)

    assert result["result"] == "INCOMPLETE"
    assert result["unreadable"] == [
        {
            "uri": MANAGER,
            "status": 200,
            "error": "Response body is empty or not a JSON object",
        }
    ]


@pytest.mark.parametrize(
    "response",
    [FakeResponse({}, status=500), RetriesExhaustedError(), FakeResponse([])],
)
def test_unreadable_second_system_is_incomplete(validate, response):
    result, _ = validate(_service_with_second_system(response))

    # The first system alone meets every requirement, so no row shows that
    # the second one was not checked
    rows = _rows(result)
    assert rows[("ComputerSystem", "")]["result"] == "PASS"
    assert [i["uri"] for i in rows[("ComputerSystem", "/PowerState")]["instances"]] == [
        SYSTEM
    ]
    assert result["summary"]["fail"] == 0
    assert [resource["uri"] for resource in result["unreadable"]] == [SECOND_SYSTEM]
    assert result["result"] == "INCOMPLETE"
    assert result["error"] is None


def test_failed_requirement_outranks_unreadable_resource(validate):
    service = _service_with_second_system(FakeResponse({}, status=500))
    del service[SYSTEM]["PowerState"]

    result, _ = validate(service)

    assert result["unreadable"]
    assert result["result"] == "FAIL"


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def test_results_are_json_serializable(validate):
    passed, _ = validate(_conforming_service())
    failed, _ = validate(_service_without_power_state())
    incomplete, _ = validate(_service_with_second_system(FakeResponse([])))
    error = redfish_profile.validate_profile("")

    for result, expected in [
        (passed, "PASS"),
        (failed, "FAIL"),
        (incomplete, "INCOMPLETE"),
        (error, "ERROR"),
    ]:
        assert json.loads(json.dumps(result)) == result
        assert result["result"] == expected


def test_password_is_neither_returned_nor_logged(validate, client_factory, loguru_logs):
    results = [validate(_conforming_service())[0]]
    client_factory.side_effect = InvalidCredentialsError("HTTP 401")
    results.append(redfish_profile.validate_profile("node-1"))

    assert [result["result"] for result in results] == ["PASS", "ERROR"]
    assert PASSWORD not in json.dumps(results)
    assert loguru_logs
    assert not any(PASSWORD in record["message"] for record in loguru_logs)


def test_client_info_logging_is_disabled(validate):
    # At this level the client logs the response to the login request
    client_logger = logging.getLogger("redfish.rest.v1")
    client_logger.setLevel(logging.INFO)

    validate(_conforming_service())

    assert not client_logger.isEnabledFor(logging.INFO)
    assert client_logger.isEnabledFor(logging.WARNING)


def test_validator_output_goes_to_the_debug_log(validate, capsys, loguru_logs):
    validate(_conforming_service())

    assert capsys.readouterr().out == ""
    assert f"Validating {SYSTEM}..." in _messages(loguru_logs, "DEBUG")


def test_profile_error_output_goes_to_the_debug_log(
    client_factory, monkeypatch, tmp_path, capsys, loguru_logs
):
    monkeypatch.setattr(
        settings, "REDFISH_INTEROP_PROFILE_PATH", str(tmp_path / "missing.json")
    )

    redfish_profile.validate_profile("node-1")

    assert capsys.readouterr().out == ""
    assert any(
        message.startswith("Could not load profile")
        for message in _messages(loguru_logs, "DEBUG")
    )


def test_outcome_is_logged(validate, loguru_logs):
    result, _ = validate(_conforming_service())

    counts = ", ".join(f"{name}: {n}" for name, n in result["summary"].items())
    records = [
        message
        for message in _messages(loguru_logs, "INFO")
        if "node-1" in message and "PASS" in message and counts in message
    ]
    assert len(records) == 1


def test_error_is_logged(loguru_logs):
    result = redfish_profile.validate_profile("")

    assert _messages(loguru_logs, "ERROR") == [result["error"]]
