# SPDX-License-Identifier: Apache-2.0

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

    secrets_path = "/opt/configuration/environments/openstack/secrets.yml"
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


SECURE_FILES = {
    "/etc/openstack/secure.yml": "/tmp/secure.yml",
    "/etc/openstack/secure.yaml": "/tmp/secure.yaml",
}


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
                "Use os_password_<cloud> in "
                "/opt/configuration/environments/openstack/secrets.yml instead"
            )
            continue
        return path
    return None


def get_cloud_helpers():
    return setup_cloud_environment, get_openstack_connection, cleanup_cloud_environment


def setup_cloud_environment(cloud):
    """
    Set up cloud configuration environment for OpenStack commands.

    Loads the password for the specified cloud profile. First tries to load
    from secrets.yml using os_password_<cloud> pattern. Falls back to using
    /etc/openstack/secure.yml if it exists (backward compatibility).

    Args:
        cloud (str): The cloud profile name

    Returns:
        tuple: (password, temp_files_to_cleanup, original_cwd, success)
               - password: for direct SDK usage, or None if using secure.yml fallback
               - temp_files_to_cleanup: list of temp files to clean up
               - original_cwd: original working directory
               - success: whether setup succeeded
    """
    temp_files_to_cleanup = []
    original_cwd = os.getcwd()

    if not cloud:
        logger.warning("No cloud parameter provided, skipping cloud configuration")
        return None, temp_files_to_cleanup, original_cwd, False

    # Try new approach: load password from secrets.yml
    password = get_cloud_password(cloud)

    # Fallback: check if /etc/openstack/secure.yml exists (backward compatibility)
    if not password:
        src_secure = find_secure_file()
        if src_secure is None:
            cloud_normalized = cloud.replace("-", "_")
            logger.error(
                f"No credentials found for cloud '{cloud}'. "
                f"Set 'os_password_{cloud_normalized}' in "
                "/opt/configuration/environments/openstack/secrets.yml"
            )
            return None, temp_files_to_cleanup, original_cwd, False
        dst_secure = SECURE_FILES[src_secure]

        logger.debug(
            f"Using /opt/configuration/environments/openstack/secure.yml for cloud '{cloud}'"
        )

        # Copy clouds.yaml and secure.yml to /tmp for subprocess-based commands
        try:
            # Copy clouds.yaml
            if os.path.exists("/etc/openstack/clouds.yaml"):
                shutil.copy2("/etc/openstack/clouds.yaml", "/tmp/clouds.yaml")
                temp_files_to_cleanup.append("/tmp/clouds.yaml")
            elif os.path.exists("/etc/openstack/clouds.yml"):
                shutil.copy2("/etc/openstack/clouds.yml", "/tmp/clouds.yml")
                temp_files_to_cleanup.append("/tmp/clouds.yml")

            # Copy secure.yml
            shutil.copy2(src_secure, dst_secure)
            temp_files_to_cleanup.append(dst_secure)

            # Change working directory to /tmp so subprocesses find the config
            os.chdir("/tmp")

            return None, temp_files_to_cleanup, original_cwd, True
        except Exception as exc:
            logger.error(f"Failed to copy config files to /tmp: {exc}")
            return None, temp_files_to_cleanup, original_cwd, False

    # Password found - create temp config for subprocess-based commands
    try:
        # Determine the clouds config file
        if os.path.exists("/etc/openstack/clouds.yaml"):
            src_clouds = "/etc/openstack/clouds.yaml"
            dst_clouds = "/tmp/clouds.yaml"
        elif os.path.exists("/etc/openstack/clouds.yml"):
            src_clouds = "/etc/openstack/clouds.yml"
            dst_clouds = "/tmp/clouds.yml"
        else:
            # No clouds.yaml found - still return password for direct SDK usage
            logger.debug(f"No clouds.yaml found, but password loaded for '{cloud}'")
            return password, temp_files_to_cleanup, original_cwd, True

        # Load the clouds config
        with open(src_clouds, "r") as f:
            clouds_config = yaml.safe_load(f)

        # Inject the password into the cloud profile
        if "clouds" in clouds_config and cloud in clouds_config["clouds"]:
            if "auth" not in clouds_config["clouds"][cloud]:
                clouds_config["clouds"][cloud]["auth"] = {}
            clouds_config["clouds"][cloud]["auth"]["password"] = password
        else:
            logger.warning(f"Cloud profile '{cloud}' not found in clouds config")
            return None, temp_files_to_cleanup, original_cwd, False

        # Write the combined config to /tmp for subprocess-based commands
        with open(dst_clouds, "w") as f:
            yaml.dump(clouds_config, f)
        temp_files_to_cleanup.append(dst_clouds)

        # Create an empty secure.yml in /tmp to prevent SDK from reading
        # /etc/openstack/secure.yml which might have a different (wrong) password
        dst_secure = "/tmp/secure.yml"
        with open(dst_secure, "w") as f:
            yaml.dump({}, f)
        temp_files_to_cleanup.append(dst_secure)

        # Change working directory to /tmp so subprocesses find the config
        os.chdir("/tmp")

        logger.debug(f"Successfully set up cloud environment for '{cloud}'")
        return password, temp_files_to_cleanup, original_cwd, True

    except Exception as exc:
        logger.error(f"Failed to set up cloud environment for '{cloud}': {exc}")
        return None, temp_files_to_cleanup, original_cwd, False


def cloud_config_env(temp_files):
    """Map the files written by setup_cloud_environment to the environment
    variables openstacksdk reads for them.

    Args:
        temp_files (list): Paths returned by setup_cloud_environment

    Returns:
        dict: OS_CLIENT_CONFIG_FILE and/or OS_CLIENT_SECURE_FILE, for the
        kinds present in temp_files
    """
    env = {}
    for path in temp_files:
        name = os.path.basename(path)
        if name in ("clouds.yml", "clouds.yaml"):
            env["OS_CLIENT_CONFIG_FILE"] = path
        elif name in ("secure.yml", "secure.yaml"):
            env["OS_CLIENT_SECURE_FILE"] = path
    return env


def cleanup_cloud_environment(temp_files_to_cleanup, original_cwd):
    """
    Clean up temporary files and restore working directory.

    Args:
        temp_files_to_cleanup (list): List of temporary files to remove
        original_cwd (str): Original working directory to restore
    """
    # Restore working directory
    try:
        os.chdir(original_cwd)
    except Exception as exc:
        logger.warning(f"Could not restore original working directory: {exc}")

    # Clean up temporary files
    for temp_file in temp_files_to_cleanup:
        try:
            if os.path.exists(temp_file):
                os.remove(temp_file)
                logger.debug(f"Cleaned up temporary file: {temp_file}")
        except Exception as exc:
            logger.warning(f"Could not remove temporary file {temp_file}: {exc}")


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
    password, temp_files_to_cleanup, original_cwd, cloud_setup_success = (
        setup_cloud_environment(cloud)
    )

    try:
        if not cloud_setup_success:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        return run_command(
            request_id,
            command,
            {},
            *arguments,
            publish=publish,
            locking=locking,
            auto_release_time=auto_release_time,
            ignore_env=True,
        )
    finally:
        cleanup_cloud_environment(temp_files_to_cleanup, original_cwd)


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
        password, temp_files_to_cleanup, original_cwd, cloud_setup_success = (
            setup_cloud_environment(cloud)
        )

        try:
            if not cloud_setup_success:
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
                    {},
                    *sanitized_args,
                    publish=publish,
                    locking=locking,
                    auto_release_time=auto_release_time,
                    ignore_env=True,
                )
        finally:
            cleanup_cloud_environment(temp_files_to_cleanup, original_cwd)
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

    # Setup cloud environment (changes to /tmp)
    password, temp_files_to_cleanup, original_cwd, cloud_setup_success = (
        setup_cloud_environment(cloud)
    )

    try:
        if not cloud_setup_success:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        # Change to working directory required by openstack-project-manager
        os.chdir("/openstack-project-manager")

        # The scripts import the openstack_project_manager package, which is
        # not installed, so the checkout has to be on the module search path
        return run_command(
            self.request.id,
            command,
            {
                "PYTHONPATH": "/openstack-project-manager",
                **cloud_config_env(temp_files_to_cleanup),
            },
            *full_arguments,
            publish=publish,
            locking=locking,
            auto_release_time=auto_release_time,
            ignore_env=True,
        )
    finally:
        cleanup_cloud_environment(temp_files_to_cleanup, original_cwd)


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

    # Setup cloud environment (changes to /tmp)
    password, temp_files_to_cleanup, original_cwd, cloud_setup_success = (
        setup_cloud_environment(cloud)
    )

    try:
        if not cloud_setup_success:
            logger.error(
                "Aborting command execution: cloud environment setup failed "
                f"for cloud '{cloud}'"
            )
            return 1

        # Change to working directory required by openstack-project-manager
        os.chdir("/openstack-project-manager")

        # The scripts import the openstack_project_manager package, which is
        # not installed, so the checkout has to be on the module search path
        return run_command(
            self.request.id,
            command,
            {
                "PYTHONPATH": "/openstack-project-manager",
                **cloud_config_env(temp_files_to_cleanup),
            },
            *full_arguments,
            publish=publish,
            locking=locking,
            auto_release_time=auto_release_time,
            ignore_env=True,
        )
    finally:
        cleanup_cloud_environment(temp_files_to_cleanup, original_cwd)
