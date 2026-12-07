# SPDX-License-Identifier: Apache-2.0

from dataclasses import dataclass, field
import enum
from celery import Celery
import os
import re
import shutil
import tempfile
import yaml
from loguru import logger

from osism import settings, utils
from osism.tasks import Config, run_command
from osism.tasks.conductor.utils import load_yaml_file

app = Celery("openstack")
app.config_from_object(Config)

OPENSTACK_CONFIG_DIR = "/etc/openstack"
SECRETS_FILE = "/opt/configuration/environments/openstack/secrets.yml"
# Generated client configs hold a password: keep them in memory, not on disk
CLOUD_ENV_DIR = "/dev/shm"


@app.on_after_configure.connect
def setup_periodic_tasks(sender, **kwargs):
    pass


@app.task(bind=True, name="osism.tasks.openstack.image_get")
def image_get(self, image_name):
    conn = utils.get_openstack_connection()
    result = conn.image.find_image(image_name)
    return result


@app.task(bind=True, name="osism.tasks.openstack.network_get")
def network_get(self, network_name):
    conn = utils.get_openstack_connection()
    result = conn.network.find_network(network_name)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_create")
def baremetal_node_create(self, node_name, attributes=None):
    if attributes is None:
        attributes = {}
    attributes.update({"name": node_name})
    conn = utils.get_openstack_connection()
    result = conn.baremetal.create_node(**attributes)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_delete")
def baremetal_node_delete(self, node_or_id):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.delete_node(node_or_id)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_update")
def baremetal_node_update(self, node_id_or_name, attributes=None):
    if attributes is None:
        attributes = {}
    conn = utils.get_openstack_connection()
    result = conn.baremetal.update_node(node_id_or_name, **attributes)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_show")
def baremetal_node_show(self, node_id_or_name, ignore_missing=False):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.find_node(node_id_or_name, ignore_missing)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_list")
def baremetal_node_list(self):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.nodes()
    return list(result)


def get_baremetal_nodes():
    """Get all baremetal nodes with their details.

    This is a generalized function that can be used by both
    CLI commands and API endpoints to retrieve baremetal node information.

    Returns:
        list: List of dictionaries containing node information
    """
    conn = utils.get_openstack_connection()
    nodes = conn.baremetal.nodes(details=True)

    # Convert generator to list and extract relevant fields
    node_list = []
    for node in nodes:
        # OpenStack SDK returns Resource objects, not dicts - use attribute access
        node_name = getattr(node, "name", None)

        node_info = {
            "uuid": getattr(node, "uuid", None) or getattr(node, "id", None),
            "name": node_name,
            "device_role": None,
            "primary_ip4": None,
            "primary_ip6": None,
            "power_state": getattr(node, "power_state", None),
            "provision_state": getattr(node, "provision_state", None),
            "maintenance": getattr(node, "maintenance", None),
            "maintenance_reason": getattr(node, "maintenance_reason", None),
            "fault": getattr(node, "fault", None),
            "instance_uuid": getattr(node, "instance_uuid", None),
            "driver": getattr(node, "driver", None),
            "resource_class": getattr(node, "resource_class", None),
            "conductor": getattr(node, "conductor", None),
            "owner": getattr(node, "owner", None),
            "lessee": getattr(node, "lessee", None),
            "description": getattr(node, "description", None),
            "allocation_uuid": getattr(node, "allocation_uuid", None),
            "traits": getattr(node, "traits", None) or [],
            "properties": getattr(node, "properties", {}),
            "extra": getattr(node, "extra", {}),
            "redfish_address": (getattr(node, "driver_info", None) or {}).get(
                "redfish_address"
            ),
            "last_error": getattr(node, "last_error", None),
            "provision_updated_at": getattr(node, "provision_updated_at", None),
            "created_at": getattr(node, "created_at", None),
            "updated_at": getattr(node, "updated_at", None),
        }
        node_list.append(node_info)

    return node_list


def get_baremetal_node_netbox_info(node_name):
    """Get NetBox information for a single baremetal node.

    Returns:
        dict with device_role, primary_ip4, primary_ip6, netbox_url
    """
    result = {
        "device_role": None,
        "primary_ip4": None,
        "primary_ip6": None,
        "netbox_url": None,
    }

    if not utils.nb or not node_name:
        return result

    try:
        device = utils.nb.dcim.devices.get(name=node_name)
        if not device:
            devices = utils.nb.dcim.devices.filter(cf_inventory_hostname=node_name)
            if devices:
                device = list(devices)[0]
        if device:
            if device.role and hasattr(device.role, "name"):
                result["device_role"] = device.role.name
            if device.primary_ip4:
                result["primary_ip4"] = str(device.primary_ip4).split("/")[0]
            if device.primary_ip6:
                result["primary_ip6"] = str(device.primary_ip6).split("/")[0]
            if settings.NETBOX_URL and device.id:
                result["netbox_url"] = (
                    f"{settings.NETBOX_URL.rstrip('/')}/dcim/devices/{device.id}/"
                )
    except Exception as e:
        logger.debug(f"Could not get NetBox info for {node_name}: {e}")

    return result


def get_baremetal_nodes_netbox_info(node_names):
    """Get NetBox information for multiple baremetal nodes.

    Args:
        node_names: list of node name strings

    Returns:
        dict mapping node_name to {device_role, primary_ip4, primary_ip6}
    """
    result = {}

    if not utils.nb or not node_names:
        return result

    for node_name in node_names:
        result[node_name] = get_baremetal_node_netbox_info(node_name)

    return result


def get_baremetal_node_ports(node_uuid):
    """Get all ports for a specific baremetal node.

    Returns:
        list: List of dictionaries containing port information
    """
    conn = utils.get_openstack_connection()
    ports = conn.baremetal.ports(details=True, node_uuid=node_uuid)

    port_list = []
    for port in ports:
        port_info = {
            "uuid": getattr(port, "uuid", None) or getattr(port, "id", None),
            "address": getattr(port, "address", None),
            "node_uuid": getattr(port, "node_uuid", None),
            "pxe_enabled": getattr(port, "pxe_enabled", None),
            "created_at": getattr(port, "created_at", None),
            "updated_at": getattr(port, "updated_at", None),
        }
        port_list.append(port_info)

    return port_list


def _mask_node_secret_parameters(
    node_name, kernel_append_params, netplan_parameters, frr_parameters
):
    """Mask secret values in a node's kernel/netplan/FRR parameters.

    Encapsulates the dependency on ``osism.tasks.conductor.utils`` (vault
    handling and secret masking), so callers -- and their tests -- do not need
    to reach into conductor implementation details. Secrets are read from the
    node's NetBox ``secrets`` custom field; any failure along the NetBox/vault
    path degrades to returning the parameters unmasked.

    Returns:
        The ``(kernel_append_params, netplan_parameters, frr_parameters)``
        triple with secret values replaced by ``***``.
    """
    from osism.tasks.conductor.utils import (
        VaultDecryptError,
        deep_decrypt,
        get_vault,
        mask_secrets,
    )

    secret_values = set()
    if utils.nb and node_name:
        try:
            device = utils.nb.dcim.devices.get(name=node_name)
            if not device:
                devices = utils.nb.dcim.devices.filter(cf_inventory_hostname=node_name)
                if devices:
                    device = list(devices)[0]

            if device:
                node_secrets = device.custom_fields.get("secrets", {})
                if node_secrets is None:
                    node_secrets = {}

                # Collect ironic_osism_* parameter names BEFORE decryption
                # so they're available even if vault decryption fails.
                # Convention: ironic_osism_aa -> osism-aa in kernel_append_params
                secret_param_names = set()
                for key in node_secrets:
                    if isinstance(key, str) and key.lower().startswith("ironic_osism_"):
                        param_name = key[len("ironic_") :].replace(  # noqa: E203
                            "_", "-"
                        )
                        secret_param_names.add(param_name)

                try:
                    deep_decrypt(node_secrets, get_vault())
                except VaultDecryptError as exc:
                    # The name-based masking below still applies
                    logger.warning(f"Could not decrypt secrets of {node_name}: {exc}")

                # Collect secret values using the same logic as dry-run
                # (matches _is_secret_key + dry-run secret collection)
                for key, value in node_secrets.items():
                    if isinstance(value, str) and (
                        "password" in key.lower()
                        or "secret" in key.lower()
                        or key.lower().startswith("ironic_osism_")
                    ):
                        secret_values.add(value.strip())

                # Replace secret values in kernel_append_params
                if kernel_append_params:
                    for sv in secret_values:
                        if sv:
                            kernel_append_params = kernel_append_params.replace(
                                sv, "***"
                            )

                    # Also mask by parameter name for ironic_osism_* params.
                    # This catches cases where vault decryption failed and
                    # the secret values could not be collected.
                    for param_name in secret_param_names:
                        kernel_append_params = re.sub(
                            rf"\b{re.escape(param_name)}=\S+",
                            f"{param_name}=***",
                            kernel_append_params,
                        )
        except Exception as e:
            logger.debug(f"Could not mask secrets for {node_name}: {e}")

    # Mask secrets in frr_parameters and netplan_parameters
    # This catches keys containing 'password'/'secret' and 'ironic_osism_*' prefixed keys,
    # and also replaces any collected secret values found in string values.
    if frr_parameters:
        frr_parameters = mask_secrets(
            frr_parameters, mask="***", secret_values=secret_values
        )
    if netplan_parameters:
        netplan_parameters = mask_secrets(
            netplan_parameters, mask="***", secret_values=secret_values
        )

    return kernel_append_params, netplan_parameters, frr_parameters


def get_baremetal_node_parameters(node_uuid):
    """Get kernel append params, netplan params, and FRR params for a node.

    Extracts parameters from the Ironic node's extra field and masks
    any secret values (from NetBox secrets custom field) with '***'.

    Returns:
        dict with kernel_append_params, netplan_parameters, frr_parameters
    """
    import json

    conn = utils.get_openstack_connection()
    node = conn.baremetal.get_node(node_uuid)

    extra = getattr(node, "extra", {}) or {}

    # Parse instance_info from extra (stored as JSON string)
    instance_info = {}
    if "instance_info" in extra:
        try:
            instance_info = json.loads(extra["instance_info"])
        except (json.JSONDecodeError, TypeError):
            pass

    kernel_append_params = instance_info.get("kernel_append_params", "")

    # Parse netplan_parameters from extra
    netplan_parameters = {}
    if "netplan_parameters" in extra:
        try:
            netplan_parameters = json.loads(extra["netplan_parameters"])
        except (json.JSONDecodeError, TypeError):
            pass

    # Parse frr_parameters from extra
    frr_parameters = {}
    if "frr_parameters" in extra:
        try:
            frr_parameters = json.loads(extra["frr_parameters"])
        except (json.JSONDecodeError, TypeError):
            pass

    node_name = getattr(node, "name", None)
    kernel_append_params, netplan_parameters, frr_parameters = (
        _mask_node_secret_parameters(
            node_name, kernel_append_params, netplan_parameters, frr_parameters
        )
    )

    return {
        "kernel_append_params": kernel_append_params or None,
        "netplan_parameters": netplan_parameters or None,
        "frr_parameters": frr_parameters or None,
    }


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_validate")
def baremetal_node_validate(self, node_id_or_name):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.validate_node(node_id_or_name, required=())
    return result


@app.task(
    bind=True,
    name="osism.tasks.openstack.baremetal_node_wait_for_nodes_provision_state",
)
def baremetal_node_wait_for_nodes_provision_state(self, node_id_or_name, state):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.wait_for_nodes_provision_state([node_id_or_name], state)
    if len(result) > 0:
        return result[0]
    else:
        return None


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_set_boot_device")
def baremetal_node_set_boot_device(self, node, device, persistent=False):
    conn = utils.get_openstack_connection()
    conn.baremetal.set_node_boot_device(node, device, persistent=persistent)


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_set_provision_state")
def baremetal_node_set_provision_state(self, node, state):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.set_node_provision_state(node, state)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_set_power_state")
def baremetal_node_set_power_state(self, node, state, wait=False, timeout=None):
    conn = utils.get_openstack_connection()
    conn.baremetal.set_node_power_state(node, state)
    if wait:
        result = conn.baremetal.wait_for_node_power_state(node, state, timeout=timeout)
    else:
        result = conn.baremetal.get_node(node)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_port_list")
def baremetal_port_list(self, details=False, attributes=None):
    if attributes is None:
        attributes = {}
    conn = utils.get_openstack_connection()
    result = conn.baremetal.ports(details=details, **attributes)
    return list(result)


@app.task(bind=True, name="osism.tasks.openstack.baremetal_port_create")
def baremetal_port_create(self, attributes=None):
    if attributes is None:
        attributes = {}
    conn = utils.get_openstack_connection()
    result = conn.baremetal.create_port(**attributes)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_port_delete")
def baremetal_port_delete(self, port_or_id):
    conn = utils.get_openstack_connection()
    result = conn.baremetal.delete_port(port_or_id)
    return result


@app.task(bind=True, name="osism.tasks.openstack.baremetal_node_set_target_raid_config")
def baremetal_node_set_target_raid_config(self, node_id_or_name, target_raid_config):
    conn = utils.get_openstack_connection()
    node = conn.baremetal.get_node(node_id_or_name)
    response = conn.baremetal.put(
        f"/nodes/{node['uuid']}/states/raid",
        microversion="1.12",
        json=target_raid_config,
    )
    return response.ok, response.content


def get_cloud_password(cloud):
    """
    Load and decrypt the OpenStack password for a specific cloud profile
    from the secrets.yml file.

    This function supports both encrypted (Ansible Vault) and unencrypted
    secrets files. Encrypted files are decrypted using the vault password,
    while unencrypted files are read directly (development mode fallback).

    Args:
        cloud (str): The cloud profile name

    Returns:
        str: The decrypted password or None if not found/decryptable
    """
    if not cloud:
        logger.warning("No cloud parameter provided for password lookup")
        return None

    secrets_path = SECRETS_FILE
    # Replace hyphens with underscores for password key (admin-system -> admin_system)
    cloud_normalized = cloud.replace("-", "_")
    password_key = f"os_password_{cloud_normalized}"

    try:
        # Check if secrets file exists
        if not os.path.exists(secrets_path):
            logger.warning(f"Secrets file not found: {secrets_path}")
            return None

        decrypted_secrets = load_yaml_file(secrets_path)
        if not decrypted_secrets or not isinstance(decrypted_secrets, dict):
            logger.warning(
                f"Empty or invalid secrets file after decryption: {secrets_path}"
            )
            return None

        # Extract the password for the specified cloud - validate key format first
        if not password_key.isidentifier() or not password_key.startswith(
            "os_password_"
        ):
            logger.error(f"Invalid password key format: '{password_key}'")
            return None

        password = decrypted_secrets.get(password_key)

        if password is not None:
            # Convert password to string and strip whitespace
            password_str = str(password).strip()
            if password_str:
                logger.debug(f"Successfully loaded password for cloud '{cloud}'")
                return password_str
            else:
                logger.warning(
                    f"Password key '{password_key}' is empty after conversion"
                )
                return None
        else:
            logger.debug(f"Password key '{password_key}' not found in {secrets_path}")
            return None

    except Exception as exc:
        logger.error(f"Failed to load/decrypt password for cloud '{cloud}': {exc}")
        return None


SECURE_FILES = (
    f"{OPENSTACK_CONFIG_DIR}/secure.yml",
    f"{OPENSTACK_CONFIG_DIR}/secure.yaml",
)

# The variables openstacksdk reads to locate clouds.yaml and secure.yaml; they
# take precedence over its search path (working directory, ~/.config/openstack,
# /etc/openstack).
CLOUD_ENV_VARS = ("OS_CLIENT_CONFIG_FILE", "OS_CLIENT_SECURE_FILE")


class CloudSetup(enum.Enum):
    READY = "ready"
    ERROR = "error"


@dataclass
class CloudEnvironment:
    """The client configuration prepared for one call against one cloud.

    ``env`` holds the ``OS_CLIENT_*_FILE`` variables to hand to a subprocess
    (or, through the compatibility shim, to the process); ``tmpdir`` is the
    private directory holding generated files, removed by
    ``release_cloud_environment``. ``saved_environ`` is used only by the shim.
    """

    status: CloudSetup
    password: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    tmpdir: str | None = None
    saved_environ: dict[str, str | None] | None = None

    @property
    def ok(self) -> bool:
        return self.status is CloudSetup.READY


def _is_vault_encrypted(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(b"$ANSIBLE_VAULT")) == b"$ANSIBLE_VAULT"
    except OSError:
        return False


def find_secure_file():
    """Return the first plain-text secure.yml/secure.yaml, or None.

    openstacksdk cannot read Ansible Vault, so an encrypted file is skipped
    with a warning; os_password_<cloud> in secrets.yml replaces it.
    """
    for path in SECURE_FILES:
        if not os.path.exists(path):
            continue
        if _is_vault_encrypted(path):
            logger.warning(
                f"Ignoring {path}: it is vault-encrypted and cannot be read. "
                f"Use os_password_<cloud> in {SECRETS_FILE} instead"
            )
            continue
        return path
    return None


def _find_clouds_file():
    for name in ("clouds.yaml", "clouds.yml"):
        path = os.path.join(OPENSTACK_CONFIG_DIR, name)
        if os.path.exists(path):
            return path
    return None


def _write_private_yaml(path, data):
    """Write ``data`` to a new file only the current user can read."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        yaml.safe_dump(data, f)


def get_cloud_helpers():
    return setup_cloud_environment, get_openstack_connection, cleanup_cloud_environment


def prepare_cloud_environment(cloud: str) -> CloudEnvironment:
    """
    Prepare the OpenStack client configuration for one call.

    Loads the password for the cloud profile from secrets.yml
    (os_password_<cloud>). With a password and a clouds.yaml, a copy of
    clouds.yaml with the password injected and an empty secure.yaml (so a
    stale or encrypted secure.yml is not read) are written into a private
    directory under CLOUD_ENV_DIR. Without a password, a plain-text
    secure.yml/secure.yaml in the config directory is used as it is
    (backward compatibility).

    Nothing process-global is changed: the result's ``env`` names the files
    for the caller to pass to a subprocess. Every result, successful or not,
    is to be handed to ``release_cloud_environment``.

    Args:
        cloud (str): The cloud profile name

    Returns:
        CloudEnvironment: status, password (for direct SDK use), env, tmpdir
    """
    if not cloud:
        logger.warning("No cloud parameter provided, skipping cloud configuration")
        return CloudEnvironment(CloudSetup.ERROR)

    password = get_cloud_password(cloud)
    src_clouds = _find_clouds_file()

    if not password:
        src_secure = find_secure_file()
        if src_secure is None:
            cloud_normalized = cloud.replace("-", "_")
            logger.error(
                f"No credentials found for cloud '{cloud}'. "
                f"Set 'os_password_{cloud_normalized}' in {SECRETS_FILE}"
            )
            return CloudEnvironment(CloudSetup.ERROR)

        logger.debug(f"Using {src_secure} for cloud '{cloud}'")
        env = {"OS_CLIENT_SECURE_FILE": src_secure}
        if src_clouds is not None:
            env["OS_CLIENT_CONFIG_FILE"] = src_clouds
        return CloudEnvironment(CloudSetup.READY, env=env)

    if src_clouds is None:
        # Still return the password for direct SDK usage
        logger.debug(f"No clouds.yaml found, but password loaded for '{cloud}'")
        return CloudEnvironment(CloudSetup.READY, password=password)

    tmpdir = None
    try:
        with open(src_clouds, "r") as f:
            clouds_config = yaml.safe_load(f)

        clouds = (
            clouds_config.get("clouds") if isinstance(clouds_config, dict) else None
        )
        if not isinstance(clouds, dict) or cloud not in clouds:
            logger.warning(f"Cloud profile '{cloud}' not found in clouds config")
            return CloudEnvironment(CloudSetup.ERROR)

        profile = clouds[cloud] or {}
        clouds[cloud] = profile
        if not profile.get("auth"):
            profile["auth"] = {}
        profile["auth"]["password"] = password

        # mkdtemp creates the directory with mode 0700 and a unique name, so
        # concurrent calls never share or overwrite each other's files
        tmpdir = tempfile.mkdtemp(prefix="osism-openstack-", dir=CLOUD_ENV_DIR)
        dst_clouds = os.path.join(tmpdir, "clouds.yaml")
        dst_secure = os.path.join(tmpdir, "secure.yaml")
        _write_private_yaml(dst_clouds, clouds_config)
        # An empty secure.yaml keeps the SDK from reading
        # /etc/openstack/secure.yml, which may hold a different password
        _write_private_yaml(dst_secure, {})
    except Exception as exc:
        logger.error(f"Failed to set up cloud environment for '{cloud}': {exc}")
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return CloudEnvironment(CloudSetup.ERROR)

    logger.debug(f"Successfully set up cloud environment for '{cloud}'")
    return CloudEnvironment(
        CloudSetup.READY,
        password=password,
        env={"OS_CLIENT_CONFIG_FILE": dst_clouds, "OS_CLIENT_SECURE_FILE": dst_secure},
        tmpdir=tmpdir,
    )


def release_cloud_environment(cloud_env: CloudEnvironment) -> None:
    """Remove the files generated for ``cloud_env``; safe to call repeatedly."""
    if cloud_env.tmpdir is not None:
        shutil.rmtree(cloud_env.tmpdir, ignore_errors=True)


def setup_cloud_environment(cloud):
    """
    Compatibility shim for in-process (openstacksdk) callers.

    Prepares the cloud environment and, on success, applies its ``env`` to
    ``os.environ`` so that ``openstack.connect`` finds the generated config.
    On failure the environment is released right away, as callers return
    without calling ``cleanup_cloud_environment``.

    Args:
        cloud (str): The cloud profile name

    Returns:
        tuple: (password, temp_files_to_cleanup, original_cwd, success)
               - password: for direct SDK usage, or None
               - temp_files_to_cleanup: the CloudEnvironment, for
                 cleanup_cloud_environment
               - original_cwd: the working directory (it is not changed)
               - success: whether setup succeeded
    """
    cloud_env = prepare_cloud_environment(cloud)
    if not cloud_env.ok:
        release_cloud_environment(cloud_env)
        return None, [], os.getcwd(), False

    cloud_env.saved_environ = {name: os.environ.get(name) for name in CLOUD_ENV_VARS}
    os.environ.update(cloud_env.env)
    return cloud_env.password, [cloud_env], os.getcwd(), True


def cleanup_cloud_environment(temp_files_to_cleanup, original_cwd):
    """
    Undo ``setup_cloud_environment``: restore the ``OS_CLIENT_*_FILE``
    variables and release every CloudEnvironment in the list.

    Args:
        temp_files_to_cleanup (list): As returned by setup_cloud_environment;
            anything that is not a CloudEnvironment is ignored
        original_cwd (str): Unused; the working directory is never changed
    """
    for cloud_env in temp_files_to_cleanup:
        if not isinstance(cloud_env, CloudEnvironment):
            continue
        if cloud_env.saved_environ is not None:
            for name, value in cloud_env.saved_environ.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            cloud_env.saved_environ = None
        release_cloud_environment(cloud_env)


def get_openstack_connection(cloud, password=None):
    """
    Create an OpenStack connection with proper error handling.

    Tries to connect with the provided password first. If authentication fails
    and a secure.yml exists, falls back to using credentials from secure.yml.

    Args:
        cloud (str): The cloud profile name
        password (str): Optional password to use for authentication

    Returns:
        openstack.Connection: The connection object

    Raises:
        SystemExit: On authentication or configuration errors
    """
    import openstack
    import keystoneauth1.exceptions

    def try_connect(use_password):
        if use_password:
            return openstack.connect(cloud=cloud, auth={"password": use_password})
        else:
            return openstack.connect(cloud=cloud)

    def test_connection(conn):
        # Test the connection by getting the current project
        conn.current_project
        return conn

    # First attempt: use provided password if available
    if password:
        try:
            conn = try_connect(password)
            return test_connection(conn)
        except keystoneauth1.exceptions.http.Unauthorized:
            if find_secure_file() is not None:
                logger.debug(
                    f"Password from secrets.yml failed for cloud '{cloud}', "
                    "trying secure.yml fallback"
                )
            else:
                cloud_normalized = cloud.replace("-", "_")
                logger.error(
                    f"Authentication failed for cloud '{cloud}'. "
                    f"Check 'os_password_{cloud_normalized}' in "
                    "/opt/configuration/environments/openstack/secrets.yml"
                )
                raise SystemExit(1)
        except keystoneauth1.exceptions.auth_plugins.MissingRequiredOptions as exc:
            logger.error(f"Missing configuration for cloud '{cloud}': {exc}")
            raise SystemExit(1)
        except openstack.exceptions.SDKException as exc:
            logger.error(f"OpenStack SDK error for cloud '{cloud}': {exc}")
            raise SystemExit(1)

    # Second attempt (or first if no password): use secure.yml
    try:
        conn = try_connect(None)
        return test_connection(conn)
    except keystoneauth1.exceptions.auth_plugins.MissingRequiredOptions as exc:
        missing = str(exc)
        cloud_normalized = cloud.replace("-", "_")
        if "password" in missing.lower():
            logger.error(
                f"No password configured for cloud '{cloud}'. "
                f"Set 'os_password_{cloud_normalized}' in "
                "/opt/configuration/environments/openstack/secrets.yml"
            )
        else:
            logger.error(f"Missing configuration for cloud '{cloud}': {exc}")
        raise SystemExit(1)
    except keystoneauth1.exceptions.http.Unauthorized:
        cloud_normalized = cloud.replace("-", "_")
        logger.error(
            f"Authentication failed for cloud '{cloud}'. "
            f"Check 'os_password_{cloud_normalized}' in "
            "/opt/configuration/environments/openstack/secrets.yml"
        )
        raise SystemExit(1)
    except openstack.exceptions.SDKException as exc:
        logger.error(f"OpenStack SDK error for cloud '{cloud}': {exc}")
        raise SystemExit(1)


def run_openstack_command_with_cloud(
    request_id,
    command,
    cloud,
    arguments,
    publish=True,
    locking=False,
    auto_release_time=3600,
):
    """
    Execute an OpenStack command with cloud configuration setup.

    Args:
        request_id: Celery request ID
        command (str): Command to execute
        cloud (str): Cloud profile name
        arguments (list): Command arguments
        **kwargs: Additional arguments for run_command

    Returns:
        int: Command return code
    """
    cloud_env = prepare_cloud_environment(cloud)

    try:
        if not cloud_env.ok:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        return run_command(
            request_id,
            command,
            cloud_env.env,
            *arguments,
            publish=publish,
            locking=locking,
            auto_release_time=auto_release_time,
            ignore_env=True,
        )
    finally:
        release_cloud_environment(cloud_env)


@app.task(bind=True, name="osism.tasks.openstack.image_manager")
def image_manager(
    self,
    *arguments,
    configs=None,
    publish=True,
    locking=False,
    auto_release_time=3600,
    cloud=None,
):
    # Check if tasks are locked before execution
    utils.check_task_lock_and_exit()

    command = "/usr/local/bin/openstack-image-manager"

    if configs:
        # For configs case, we need to handle image directory setup and cloud configuration
        cloud_env = prepare_cloud_environment(cloud)

        try:
            if not cloud_env.ok:
                logger.error(
                    "Aborting command execution: cloud environment setup failed "
                    f"for cloud '{cloud}'"
                )
                return 1

            with tempfile.TemporaryDirectory() as temp_dir:
                for config in configs:
                    with tempfile.NamedTemporaryFile(
                        mode="w+", suffix=".yml", dir=temp_dir, delete=False
                    ) as temp_file:
                        temp_file.write(config)

                sanitized_args = [
                    arg for arg in arguments if not arg.startswith("--images=")
                ]

                try:
                    images_index = sanitized_args.index("--images")
                    sanitized_args.pop(images_index)
                    if images_index < len(sanitized_args):
                        sanitized_args.pop(images_index)
                except ValueError:
                    pass
                sanitized_args.extend(["--images", temp_dir])

                return run_command(
                    self.request.id,
                    command,
                    cloud_env.env,
                    *sanitized_args,
                    publish=publish,
                    locking=locking,
                    auto_release_time=auto_release_time,
                    ignore_env=True,
                )
        finally:
            release_cloud_environment(cloud_env)
    else:
        # Simple case - use the generalized helper
        return run_openstack_command_with_cloud(
            self.request.id,
            command,
            cloud,
            arguments,
            publish=publish,
            locking=locking,
            auto_release_time=auto_release_time,
        )


@app.task(bind=True, name="osism.tasks.openstack.flavor_manager")
def flavor_manager(
    self,
    *arguments,
    publish=True,
    locking=False,
    auto_release_time=3600,
    cloud=None,
):
    # Check if tasks are locked before execution
    utils.check_task_lock_and_exit()

    command = "/usr/local/bin/openstack-flavor-manager"
    return run_openstack_command_with_cloud(
        self.request.id,
        command,
        cloud,
        arguments,
        publish=publish,
        locking=locking,
        auto_release_time=auto_release_time,
    )


@app.task(bind=True, name="osism.tasks.openstack.project_manager")
def project_manager(
    self,
    *arguments,
    publish=True,
    locking=False,
    auto_release_time=3600,
    cloud=None,
):
    # Check if tasks are locked before execution
    utils.check_task_lock_and_exit()

    command = "/usr/local/bin/python3"
    script_path = "/openstack-project-manager/openstack_project_manager/create.py"
    # Prepend script path to arguments
    full_arguments = [script_path] + list(arguments)

    cloud_env = prepare_cloud_environment(cloud)

    try:
        if not cloud_env.ok:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        # Change to working directory required by openstack-project-manager;
        # the worker's own working directory is restored afterwards
        original_cwd = os.getcwd()
        os.chdir("/openstack-project-manager")
        try:
            # The scripts import the openstack_project_manager package, which
            # is not installed, so the checkout has to be on the module search
            # path
            return run_command(
                self.request.id,
                command,
                {"PYTHONPATH": "/openstack-project-manager", **cloud_env.env},
                *full_arguments,
                publish=publish,
                locking=locking,
                auto_release_time=auto_release_time,
                ignore_env=True,
            )
        finally:
            os.chdir(original_cwd)
    finally:
        release_cloud_environment(cloud_env)


@app.task(bind=True, name="osism.tasks.openstack.project_manager_sync")
def project_manager_sync(
    self,
    *arguments,
    publish=True,
    locking=False,
    auto_release_time=3600,
    cloud=None,
):
    # Check if tasks are locked before execution
    utils.check_task_lock_and_exit()

    command = "/usr/local/bin/python3"
    script_path = "/openstack-project-manager/openstack_project_manager/manage.py"
    # Prepend script path to arguments
    full_arguments = [script_path] + list(arguments)

    cloud_env = prepare_cloud_environment(cloud)

    try:
        if not cloud_env.ok:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        # Change to working directory required by openstack-project-manager;
        # the worker's own working directory is restored afterwards
        original_cwd = os.getcwd()
        os.chdir("/openstack-project-manager")
        try:
            # The scripts import the openstack_project_manager package, which
            # is not installed, so the checkout has to be on the module search
            # path
            return run_command(
                self.request.id,
                command,
                {"PYTHONPATH": "/openstack-project-manager", **cloud_env.env},
                *full_arguments,
                publish=publish,
                locking=locking,
                auto_release_time=auto_release_time,
                ignore_env=True,
            )
        finally:
            os.chdir(original_cwd)
    finally:
        release_cloud_environment(cloud_env)
