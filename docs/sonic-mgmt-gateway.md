# SONiC management gateway

By default, the config generator uses the MetalBox IP as the gateway of a
switch's management network. It looks for the MetalBox IP in the OOB network of
the switch and writes it as the next hop of the default route in the `mgmt` VRF,
`mgmt|0.0.0.0/0` in the `STATIC_ROUTE` table.

## Setting another gateway

Set the key `_segment_mgmt_gateway_ipv4` to use another gateway. The key only
takes effect when the switch has an OOB IP in NetBox. Without one, no default
route is written for the `mgmt` VRF at all, whether or not the key is set.

The generator reads the key from the rendered config context of the device in
NetBox, so it can be set in two places:

- in a config context, for all switches the context is assigned to, for example
  through their site, tenant, cluster or role
- in the local context data of a device, for that switch only

NetBox merges the local context data over the config contexts, so the value set
on a device takes precedence.

Example of the config context data:

```yaml
_segment_mgmt_gateway_ipv4: 10.42.0.254
```

The value is an IPv4 address, with or without a prefix length. `10.42.0.254` and
`10.42.0.254/24` give the same next hop, because the prefix length is dropped.

## Fallback

- If the key is not set, or its value is empty, the MetalBox IP is used.
- If the value is not an IPv4 address, for example a typo or an IPv6 address,
  it is rejected: the MetalBox IP is used and a warning with the key, the value,
  the device and the reason is logged.
- The following addresses can never be a next hop and are rejected in the same
  way:
  - the OOB IP of the switch itself
  - the network address and the broadcast address of the OOB network, unless it
    is a `/31`, where both addresses are usable
  - `0.0.0.0`
  - loopback addresses (`127.0.0.0/8`)
  - multicast addresses (`224.0.0.0/4`)
  - `255.255.255.255`
- If any other address is outside the OOB network of the switch, it is still
  used and a warning is logged, because the default route may be unreachable.
- If the key is not set, or its value is empty or rejected, and no MetalBox IP
  is found either, the default route is written without a next hop and does not
  work.

## What does not change

- The NTP and DNS servers of the switch stay on the MetalBox IP.
- The control-plane ACLs keep accepting SSH, SNMP and gNMI only from sources
  inside the OOB network. A client behind the gateway with a source address
  outside that network is still dropped.
