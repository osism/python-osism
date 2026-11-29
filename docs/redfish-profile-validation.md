# Redfish profile validation

`osism manage redfish validate` checks the BMC of one bare-metal node against
Ironic's interoperability profile `OpenStackIronicProfile` v1.2.0. Run it after
a node is recorded in NetBox with its Redfish access and before the node is
enrolled in Ironic.

The DMTF
[Redfish-Interop-Validator](https://github.com/DMTF/Redfish-Interop-Validator)
3.0.5 does the evaluation. Hardware vendors are asked to run the same tool, so
both sides get their verdict from the same engine. It runs in a task on the
conductor, which resolves the Redfish address and the credentials of the node
the same way as for `osism manage redfish list`.

## Usage

```
osism manage redfish validate <hostname> [--format table|json] [--full]
```

| option | effect |
|---|---|
| `--format` | `table` (default) prints one row per requirement. `json` prints only the result document on stdout. |
| `--full` | Crawls the whole Redfish service, see [Scope](#scope). |

| exit code | meaning |
|---|---|
| 0 | PASS: no requirement failed, and the BMC served every resource the run read. |
| 1 | FAIL: at least one requirement failed. |
| 2 | INCOMPLETE: no requirement failed, but the BMC failed to serve at least one resource, see [Results](#results). |
| 2 | ERROR: the validation could not run, for example because the node has no Redfish credentials, its BMC cannot be reached, or the conductor returns no result. |

Warnings and skipped requirements do not change the exit code.

The command waits for the result, which can take several minutes. One process
of the conductor worker is busy for that time. The progress is in the conductor
log at DEBUG level. At INFO level, the log has one line when a run starts and
one when it finishes.

## Results

Each row is one requirement on a resource type, aggregated over all resources
of that type. Its result is the highest among them, in the order SKIP, PASS,
WARN, FAIL. Array indexes are left out, so all power supplies of a chassis
share their rows.

| result | meaning |
|---|---|
| PASS | The requirement is met. |
| WARN | The validator could not fully check the requirement, or the service offers only an older property that the profile replaces. |
| FAIL | A Mandatory requirement is not met, or a value or a resource version does not match the profile. |
| SKIP | A Recommended or IfImplemented requirement is absent, or the requirement cannot be tested without a write. |

The rows are what validator 3.0.5 evaluates. It does not evaluate every part of
the profile: the `Protocol` and `Registries` sections and the parameters of
actions are not checked, and produce no rows.

Below the table, each `Unreadable:` line names a resource that the BMC failed
to serve, with the HTTP status or the error. This includes a response with
status 200 whose body is empty or not a JSON object. To the validator, such a
resource looks like one that does not exist. If a resource that the node does
have is reported as not found, look for it there.

The validator adds no rows for an unreadable resource. If one of two systems
cannot be read, the rows of the other one can all be PASS. A run with
unreadable resources is therefore never a PASS: it is a FAIL if a requirement
failed, and INCOMPLETE otherwise. Fix the cause on the BMC or repeat the run.

## Scope

By default, the run reads the service root and the subtrees linked by its
properties `Systems`, `Chassis`, `Managers`, `SessionService`, `Tasks` and
`UpdateService`. They hold the 22 resource types of the profile. The run also
reads a resource outside of them if the profile checks the type of a link to
it. OEM objects are skipped.

`--full` starts at `/redfish/v1/`, follows every link, and includes OEM
objects. This is the scope of a vendor's `rf_interop_validator` run without
`--payload`. It takes longer. Use it to compare a result with the vendor's, or
if a BMC keeps resources of the profile outside the six subtrees.

Both scopes read at most 20 members of each log entry collection, the default
of the validator's own command line.

## Read-only guarantee

The run sends only `GET` requests. It sends no power action, virtual media
operation, boot override or setting change, and writes nothing to NetBox,
Ironic or disk. It is safe to repeat on a node in production. The price is that
the validator cannot try a write: if neither the `Allow` header nor
`@Redfish.WriteableProperties` shows whether a property is writable, that
requirement is a SKIP.

The exception is the Redfish session. The run creates one when it logs in and
deletes it when it is done, also after an error during the validation. If the
BMC cannot create a session, the run uses HTTP basic authentication instead. If
an error occurs after the login but before the validator is set up, there is
nothing to log out with, and the session stays until the BMC expires it.

The run does not verify the TLS certificate of the BMC. The other
`osism manage redfish` commands do not verify it either.

## The vendored profile

`files/redfish-profiles/OpenStackIronicProfile.v1_2_0.json` is an unmodified
copy:

| | |
|---|---|
| repository | `openstack/ironic`, the GitHub mirror of <https://opendev.org/openstack/ironic> |
| path | `redfish-interop-profiles/OpenStackIronicProfile.v1_2_0.json` |
| commit | `5928707e7823f66e2bbb088d9b96d2a354eadd29` |
| SHA-256 | `161f5f296dde04ce7eea5bc0a16eeb26d03a68936dda377aefac71c2ed22ddc8` |

The `Containerfile` installs it to `/etc/redfish/`. An install outside the
image sets `REDFISH_INTEROP_PROFILE_PATH` to the absolute path of a copy.

Do not rename the directory to `files/redfish`. mypy would take it for the
`redfish` package that `files/redfishMockupCreate.py` imports, and fail.

To move to a newer version:

1. Copy the new file to `files/redfish-profiles/` and remove the old one.
2. Update the default of `REDFISH_INTEROP_PROFILE_PATH` in `osism/settings.py`.
3. Update the file name, profile name, number of resource types and checksum in
   the unit tests, and the version, scope and table above in this document.
4. Check that the six subtrees still hold all resource types of the profile
   (`PROFILE_SUBTREES` in `osism/tasks/conductor/redfish_profile.py`).
5. Check that the profile still defines no use cases. The code removes the
   suffix `; Profile: <name>, Use Case: Default` from every message. A profile
   with use cases puts other titles there.

## When the validator pin moves

Validator 3.0.5 has no public result interface. Re-check these points in
`osism/tasks/conductor/redfish_profile.py` against the new version:

- The private attributes `SystemUnderTest._resources` and
  `SystemUnderTest._service_resource_results`, which the validator's own report
  module reads as well.
- The reset of the module state, `profile._parsed_profiles` and
  `profile._use_case_id_counter`. Profiles remember the resources found on a
  node. Without the reset, a worker process that has validated one node can
  report a mandatory resource that is missing on the next node as found.
- The constructor parameters of `SystemUnderTest`, which are passed by
  position.
- `validate.validate_response`, which decides whether the validator can use a
  response. The run reports the resources it rejects as unreadable.

`tests/unit/tasks/conductor/test_redfish_profile.py` runs against the installed
validator and replaces only its HTTP client. If an upgrade breaks one of these
points, the tests fail.
