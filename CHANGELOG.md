# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [v0.20261219.0] - 2026-12-19

### Added
- Add `--no-cloud` to `osism openstack` to run calls that bring their own authentication (e.g. Keystone OIDC federation) without the admin cloud profile or injected credentials (osism/python-osism#3021)

### Dependencies
- pyyaml 6.0.4 → 6.0.5 (osism/python-osism#3017)
- lucide-react 1.91.0 → 1.92.0 (osism/python-osism#3018)

## [v0.20261218.0] - 2026-12-18

### Fixed
- Fix periodic reconciler and fact-gathering tasks staying unregistered after a manager restart by dropping their Redis locks (osism/python-osism#2973)
- Fix SCS validation and project manager subprocesses running without OpenStack credentials by passing them the generated cloud config (osism/python-osism#2989)
- Fix concurrent OpenStack CLI/stress/SCS calls overwriting each other's generated cloud credentials and leaking cleartext passwords to disk by keeping per-call client config in a private in-memory (shm) directory instead of fixed /tmp paths (osism/python-osism#2989)
- `osism openstack` no longer refuses to run commands like `--version`, `--help`, or ones using application credentials when no cloud password is configured, and reports a clearer error when a cloud's vault password is unavailable or its profile is missing from `clouds.yaml` (osism/python-osism#2989)
- `osism manage amphora rotate` no longer crashes with a timezone comparison error when computing an amphora's age from an offset-less `created_at` timestamp (osism/python-osism#2995)

### Dependencies
- @tanstack/react-query 5.108.4 → 5.108.7 (osism/python-osism#2992, osism/python-osism#3004)
- @types/node 24.19.4 → 24.19.5 (osism/python-osism#3006)
- @types/react 19.3.3 → 19.3.4 (osism/python-osism#3015)
- axios 1.21.1 → 1.22.0 (osism/python-osism#2981)
- boto3 1.44.12 → 1.44.23 (osism/python-osism#2987, osism/python-osism#3007)
- community.docker 5.4.1 → 5.4.2 (osism/python-osism#3013)
- deepdiff 9.2.1 → 9.3.0 (osism/python-osism#3012)
- eslint 10.16.0 → 10.17.0 (osism/python-osism#3014)
- fastapi 0.165.0 → 0.168.0 (osism/python-osism#2988, osism/python-osism#3008)
- huey 3.5.4 → 3.5.5 (osism/python-osism#3009)
- lucide-react 1.84.0 → 1.91.0 (osism/python-osism#2975, osism/python-osism#2978, osism/python-osism#2982, osism/python-osism#2990, osism/python-osism#3003, osism/python-osism#3010)
- netbox-manager 0.20261111.0 → 0.20261204.0 (osism/python-osism#2976)
- next 16.4.6 → 16.5.1 (osism/python-osism#2980, osism/python-osism#3001)
- postcss 8.5.34 → 8.5.35 (osism/python-osism#3011)
- python-openstackclient 10.6.0 → 10.7.0 (osism/python-osism#2972)
- tailwind-merge 3.7.1 → 3.7.3 (osism/python-osism#2974, osism/python-osism#2977)
- uvicorn 0.55.0 → 0.57.0 (osism/python-osism#3002, osism/python-osism#3016)

## [v0.20261202.1] - 2026-12-02

### Dependencies
- openstack-flavor-manager 0.20261111.0 → 0.20261202.1 (osism/python-osism#2969)
- openstack-image-manager 0.20261111.0 → 0.20261202.1 (osism/python-osism#2970)

## [v0.20261202.0] - 2026-12-02

### Added
- Collect LLDP neighbours on SONiC switches for the cabling check (osism/python-osism@ca48f175)
- Add NetBox device lookups and the vendor alias index for resolving LLDP neighbours (osism/python-osism@5f11d95a)
- Add comparison of LLDP neighbours with NetBox cabling to detect missing, mismatched and swapped cables (osism/python-osism@4a04fa8b)
- Add a Redfish firmware inventory reader and the `osism manage redfish firmware` command to list firmware entries of a system (osism/python-osism#2950)
- Add the SONIC_BGP_MAX_PATHS setting to configure the conductor-wide default for max_ebgp_paths and max_ibgp_paths in SONiC BGP configuration (osism/python-osism#2947)
- Allow overriding the mgmt gateway of SONiC switches via `_segment_mgmt_gateway_ipv4` in NetBox config context (osism/python-osism#2948)
- Add redfish-interop-validator dependency and vendor the OpenStack Ironic Redfish interoperability profile for upcoming profile validation support (osism/python-osism#2951)
- Add `osism manage redfish validate` command to validate a bare-metal node's Redfish service against Ironic's `OpenStackIronicProfile` interoperability profile, with `--full` scope and `--format json` support (osism/python-osism#2951)

### Changed
- Extend `osism report lldp` into a cabling check that compares live LLDP neighbours against the cabling documented in NetBox, with filtering, strict mode and table/CSV/JSON output (osism/python-osism#2881)
- Resolve BGP multipath limits (max_ebgp_paths/max_ibgp_paths) of the SONiC default VRF per device instead of a fixed value of 2 (osism/python-osism#2947)
- Extract Redfish access resolution into a reusable helper function (osism/python-osism#2951)

### Fixed
- Remove the git metadata of openstack-simple-stress from the container image by correcting the cleanup path (osism/python-osism#2946)
- Install all Python packages in the container image in a single resolution and fail the build if it violates python-osism's own version pins (osism/python-osism#2946)
- Forward global options (`--debug`, `--help`, `--version`, `--log-file`) to the OpenStack CLI after a leading `--` in `osism openstack`, since cliff's app-level parser previously consumed them before they could reach the wrapper (osism/python-osism#2964)
- Skip a vault-encrypted `secure.yml`/`secure.yaml` fallback in the CLI instead of handing it to openstacksdk, and report the missing `os_password_<cloud>` setting instead (osism/python-osism#2963)

### Dependencies
- @types/node 24.19.2 → 24.19.4 (osism/python-osism#2954)
- @types/react 19.3.0 → 19.3.3 (osism/python-osism#2941, osism/python-osism#2944)
- autoprefixer 10.7.0 → 10.7.1 (osism/python-osism#2961)
- boto3 1.44.7 → 1.44.12 (osism/python-osism#2955)
- eslint 10.15.0 → 10.16.0 (osism/python-osism#2959)
- httpx 0.28.1 → 0.29.0 (osism/python-osism#2953)
- jc 1.26.2 → 1.26.3 (osism/python-osism#2966)
- keystoneauth1 5.19.0 → 5.20.0 (osism/python-osism#2952)
- lucide-react 1.79.0 → 1.84.0 (osism/python-osism#2942, osism/python-osism#2949, osism/python-osism#2957, osism/python-osism#2962, osism/python-osism#2967)
- openstacksdk 4.22.0 → 4.26.0 (osism/python-osism#2917, osism/python-osism#2943)
- postcss 8.5.33 → 8.5.34 (osism/python-osism#2958)
- python-cloudkittyclient 6.2.0 → 6.3.0 (osism/python-osism#2960)
- python-glanceclient 4.13.0 → 4.14.0 (osism/python-osism#2940)
- python-openstackclient 10.5.0 → 10.6.0 (osism/python-osism#2945)
- typer 0.29.2 → 0.29.3 (osism/python-osism#2956)
- uvicorn 0.54.0 → 0.55.0 (osism/python-osism#2965)

## [v0.20261127.0] - 2026-11-27

### Added
- Add `--details` option to `osism baremetal list` to show state since, target state, automated clean, maintenance reason, and last error (osism/python-osism#2886)
- Add support for a first_boot context on NetBox devices that overrides first-boot play variables without changing other plays (osism/python-osism#2928)
- Add the ceph-keys validator to run validate-ceph-keys via osism-ansible (osism/python-osism#2929)
- Add run_remote helper for running non-interactive SSH commands against remote hosts (osism/python-osism@5850b39b)
- Add the osism.utils.hardware package with MAC address normalization and natural sort helpers for hardware reports (osism/python-osism@55601de0)
- Add NetBox-based device selection for hardware reports, supporting site, role, rack, tag and other filters alongside shell-style name patterns to target nodes and SONiC switches (osism/python-osism@8cee6223)
- Add parallel SSH collection framework with Linux and SONiC hardware collectors for gathering raw device data (osism/python-osism@d6094657)
- Add parsers for collected port and LLDP data from Linux and SONiC devices (osism/python-osism@aed07caa)
- Add matching of live switch and node ports to NetBox interfaces, using port-config, alias, name, MAC and LLDP neighbor comparison (osism/python-osism@70192285)
- Add table, CSV and JSON rendering for hardware reports with selectable columns and file output (osism/python-osism#2879)
- Add a Redfish manager clock reader to the conductor and the `osism manage redfish clock` command to compare manager clocks against the conductor clock (osism/python-osism#2930)
- Collect transceiver, NIC and platform data on devices via the Linux and SONiC hardware collectors (osism/python-osism@56eb47ee)
- Parse transceiver, NIC and platform data for hardware reports (osism/python-osism@8351cabd)
- Add `report transceiver` command to report transceivers and NIC hardware of nodes and SONiC switches, selected via NetBox filters or name patterns, with table, CSV and JSON output (osism/python-osism#2880)

### Changed
- Make the SONiC interface name mapping helper public for reuse outside the conductor package (osism/python-osism@12bad459)
- Warn when the first-boot play for a baremetal node installs no operator SSH key, since the node is then reachable after deployment only through credentials built into the image (osism/python-osism#2934)

### Fixed
- Fix "manageable" provision state choice in `osism baremetal list` (osism/python-osism#2886)
- Abort baremetal node sync when Ansible Vault secrets cannot be decrypted, preventing BMC credentials from being silently replaced with default values (osism/python-osism#2898)
- Mask secret values in the baremetal node update output during ironic sync (osism/python-osism#2903)
- Fix a KeyError in baremetal node sync for drivers without mapped credentials, such as fake-hardware (osism/python-osism#2903)
- Read cached Ansible facts under both the legacy and ansible-core 2.19+ key schemas, fixing stale or missing data in `osism get facts`, `osism dump facts`, `osism get states`, the inventory facts API, the RabbitMQ node address lookup, `osism reset facts`, and the `osism apply` freshness check (osism/python-osism#2894)

### Dependencies
- autoprefixer 10.6.2 → 10.7.0 (osism/python-osism#2921)
- axios 1.21.0 → 1.21.1 (osism/python-osism#2887)
- boto3 1.43.125 → 1.44.7 (osism/python-osism#2897, osism/python-osism#2922)
- community.docker 5.4.0 → 5.4.1 (osism/python-osism#2937)
- deepdiff 9.1.0 → 9.2.1 (osism/python-osism#2910)
- eslint 10.14.0 → 10.15.0 (osism/python-osism#2900)
- fakeredis 2.40.0 → 2.41.0 (osism/python-osism#2936)
- fastapi 0.162.0 → 0.165.0 (osism/python-osism#2896, osism/python-osism#2924)
- keystoneauth1 5.18.1 → 5.19.0 (osism/python-osism#2919)
- kubernetes 37.0.1 → 37.0.3 (osism/python-osism#2866)
- loguru 0.7.3 → 0.8.0 (osism/python-osism#2893)
- lucide-react 1.70.0 → 1.79.0 (osism/python-osism#2889, osism/python-osism#2891, osism/python-osism#2902, osism/python-osism#2906, osism/python-osism#2908, osism/python-osism#2916, osism/python-osism#2925, osism/python-osism#2933, osism/python-osism#2938)
- netbox.netbox 3.23.1 → 3.24.0 (osism/python-osism#2890)
- next 16.4.5 → 16.4.6 (osism/python-osism#2888)
- postcss 8.5.32 → 8.5.33 (osism/python-osism#2901)
- pymysql 1.2.3 → 1.2.4 (osism/python-osism#2885)
- pytest-asyncio 1.4.1.post1 → 1.5.0 (osism/python-osism#2895)
- python-designateclient 7.0.0 → 7.1.0 (osism/python-osism#2911)
- python-ironicclient 6.3.0 → 6.4.0 (osism/python-osism#2912)
- python-manilaclient 6.3.0 → 6.4.0 (osism/python-osism#2918)
- python-masakariclient 8.9.0 → 8.10.0 (osism/python-osism#2913)
- python-mistralclient 6.3.0 → 6.4.0 (osism/python-osism#2914)
- python-neutronclient 14.0.0 → 14.1.0 (osism/python-osism#2915)
- python-watcherclient 4.11.0 → 4.12.0 (osism/python-osism#2909)
- pyyaml 6.0.3 → 6.0.4 (osism/python-osism#2927)
- sqlmodel 0.0.48 → 0.0.50 (osism/python-osism#2892, osism/python-osism#2899)
- tailwind-merge 3.7.0 → 3.7.1 (osism/python-osism#2923)
- @tanstack/react-query 5.107.1 → 5.108.4 (osism/python-osism#2905, osism/python-osism#2907, osism/python-osism#2920, osism/python-osism#2932, osism/python-osism#2935)
- watchdog 7.1.0 → 7.1.1 (osism/python-osism#2931)

## [v0.20261111.1] - 2026-11-11

### Dependencies
- netbox-manager 0.20261007.0 → 0.20261111.0 (osism/python-osism#2873)
- openstack-flavor-manager 0.20261007.0 → 0.20261111.0 (osism/python-osism#2874)
- openstack-image-manager 0.20261007.0 → 0.20261111.0 (osism/python-osism#2875)

## [v0.20261111.0] - 2026-11-11

### Added
- Check the built image for requirement conflicts and smoke-test bundled commands before pushing it (osism/python-osism#2828)

### Fixed
- Show the output of the image push task so push failures can be diagnosed from the job log (osism/python-osism#2832)
- Prevent premature timeouts and clock-step issues when streaming task output by keeping reads below the Redis socket timeout and measuring the inactivity deadline with a monotonic clock (osism/python-osism#2869)
- Skip creating an SSH known_hosts backup when the file is empty, avoiding a false "backup was not created properly" warning (osism/python-osism#2871)

### Dependencies
- @tanstack/react-query 5.104.5 → 5.107.1 (osism/python-osism#2835, osism/python-osism#2851, osism/python-osism#2854, osism/python-osism#2856, osism/python-osism#2861, osism/python-osism#2870)
- autoprefixer 10.6.1 → 10.6.2 (osism/python-osism#2836)
- axios 1.20.0 → 1.21.0 (osism/python-osism#2838)
- boto3 1.43.114 → 1.43.125 (osism/python-osism#2825, osism/python-osism#2843, osism/python-osism#2865)
- celery 5.6.3 → 5.7.0 (osism/python-osism#2864)
- cliff 4.16.0 → 4.17.0 (osism/python-osism#2821)
- eslint 10.13.0 → 10.14.0 (osism/python-osism#2847)
- fastapi 0.143.2 → 0.162.0 (osism/python-osism#2826, osism/python-osism#2845)
- huey 3.4.0 → 3.5.4 (osism/python-osism#2830, osism/python-osism#2852)
- jc 1.26.1 → 1.26.2 (osism/python-osism#2844)
- kombu 5.6.2 → 5.7.0 (osism/python-osism#2857)
- kubernetes 36.0.3 → 37.0.1 (osism/python-osism#2775)
- lucide-react 1.60.0 → 1.70.0 (osism/python-osism#2819, osism/python-osism#2839, osism/python-osism#2841, osism/python-osism#2842, osism/python-osism#2846, osism/python-osism#2858, osism/python-osism#2860, osism/python-osism#2862, osism/python-osism#2868)
- next 16.4.2 → 16.4.5 (osism/python-osism#2829, osism/python-osism#2855, osism/python-osism#2859)
- openstacksdk 4.21.0 → 4.22.0 (osism/python-osism#2822)
- postcss 8.5.31 → 8.5.32 (osism/python-osism#2837)
- pytest 9.1.1 → 9.2.0 (osism/python-osism#2840)
- pytest-asyncio 1.4.0 → 1.4.1.post1 (osism/python-osism#2834, osism/python-osism#2853)
- python 3.13.16 → 3.13.17-alpine3.24 (osism/python-osism#2824)
- python 3.13.17 → 3.13.18 (osism/python-osism#2867)
- python-openstackclient 10.4.0 → 10.5.0 (osism/python-osism#2823)
- redfish 3.4.1 → 3.4.2 (osism/python-osism#2831)
- setuptools 84.0.0 → 84.2.1 (osism/python-osism#2818, osism/python-osism#2827)
- watchdog 6.0.0 → 7.1.0 (osism/python-osism#2849, osism/python-osism#2863)
- websockets 17.3 → 17.4 (osism/python-osism#2848)

## [v0.20261023.0] - 2026-10-23

### Changed
- Update container base image to Alpine 3.24 and add a custom Renovate manager to keep Python and Alpine versions tracked together (osism/python-osism#2810)

### Dependencies
- next 16.4.1 → 16.4.2 (osism/python-osism#2799)
- eslint-config-next 16.4.1 → 16.4.2 (osism/python-osism#2799)
- pytest-mock 3.16.0 → 3.17.0 (osism/python-osism#2808)
- eslint 10.12.0 → 10.13.0 (osism/python-osism#2806)
- lucide-react 1.58.0 → 1.60.0 (osism/python-osism#2807, osism/python-osism#2815)
- @tanstack/react-query 5.104.2 → 5.104.5 (osism/python-osism#2798, osism/python-osism#2813)
- paramiko 5.0.0 → 5.1.0 (osism/python-osism#2809)
- postcss 8.5.30 → 8.5.31 (osism/python-osism#2812)
- jc 1.26.0 → 1.26.1 (osism/python-osism#2811)
- websockets 17.2 → 17.3 (osism/python-osism#2814)

## [v0.20261019.0] - 2026-10-19

### Changed
- Remove explicit nodeset override from the SONiC E2E Zuul job so it runs on the tenant default nodeset (osism/python-osism#2771)
- Pass options through to the openstack-simple-stress tool instead of re-declaring each one, so newer tool options (like --profile and --yes) work automatically and the wrapper no longer forces --interval 10 (osism/python-osism#2761)
- Clarify the rabbitmq console_interface fallback comment to match the quoted loopback0 default (osism/python-osism#2793)

### Dependencies
- @tanstack/react-query 5.104.1 → 5.104.2 (osism/python-osism#2787)
- @types/node 24.19.1 → 24.19.2 (osism/python-osism#2801)
- boto3 1.43.107 → 1.43.114 (osism/python-osism#2802)
- eslint-config-next 16.4.0 → 16.4.1 (osism/python-osism#2797)
- fakeredis 2.39.0 → 2.40.0 (osism/python-osism#2796)
- fastapi 0.142.2 → 0.143.2 (osism/python-osism#2780, osism/python-osism#2803)
- gitpython 3.2.0 → 3.2.1 (osism/python-osism#2794)
- hiredis 3.4.2 → 3.5.0 (osism/python-osism#2800)
- keystoneauth1 5.17.0 → 5.18.1 (osism/python-osism#2776, osism/python-osism#2788)
- lucide-react 1.52.0 → 1.58.0 (osism/python-osism#2778, osism/python-osism#2782, osism/python-osism#2790, osism/python-osism#2792, osism/python-osism#2804)
- netbox.netbox 3.23.0 → 3.23.1 (osism/python-osism#2791)
- next 16.3.8 → 16.4.1 (osism/python-osism#2773, osism/python-osism#2797)
- openstacksdk 4.20.0 → 4.21.0 (osism/python-osism#2777)
- postcss 8.5.28 → 8.5.30 (osism/python-osism#2769, osism/python-osism#2789)
- pynetbox 7.8.0 → 7.9.0 (osism/python-osism#2781)
- python-openstackclient 10.3.0 → 10.4.0 (osism/python-osism#2783)
- react 19.3.0 → 19.3.1 (osism/python-osism#2795)
- react-dom 19.3.0 → 19.3.1 (osism/python-osism#2795)
- redfish 3.4.0 → 3.4.1 (osism/python-osism#2784)
- sqlmodel 0.0.47 → 0.0.48 (osism/python-osism#2774)
- sushy 5.13.0 → 5.14.0 (osism/python-osism#2772)
- validators 0.35.0 → 0.36.0 (osism/python-osism#2786)

## [v0.20261007.0] - 2026-10-07

### Dependencies
- gitpython 3.1.62 → 3.2.0 (osism/python-osism#2749)
- @types/node 24.19.0 → 24.19.1 (osism/python-osism#2752)
- boto3 1.43.103 → 1.43.107 (osism/python-osism#2753)
- fastapi 0.141.1 → 0.142.2 (osism/python-osism#2754)
- eslint 10.11.0 → 10.12.0 (osism/python-osism#2758)
- lucide-react 1.50.0 → 1.52.0 (osism/python-osism#2759, osism/python-osism#2763)
- openstack-image-manager 0.20261001.0 → 0.20261007.0 (osism/python-osism#2760, osism/python-osism#2767)
- websockets 17.1 → 17.2 (osism/python-osism#2762)
- community.docker 5.3.0 → 5.4.0 (osism/python-osism#2764)
- netbox-manager 0.20260810.0 → 0.20261007.0 (osism/python-osism#2765)
- openstack-flavor-manager 0.20260722.0 → 0.20261007.0 (osism/python-osism#2766)

## [v0.20261005.0] - 2026-10-05

### Added
- Add `--osism-version` and `--ceph-backend` options to `osism apply` for selecting the Ceph backend of the nutshell collection (osism/python-osism#2741)

### Changed
- Select the nutshell Ceph workflow by OSISM release, using ceph-ansible below 11 and cephadm from 11 onward or on `latest` (osism/python-osism#2741)

### Fixed
- Route Ceph-environment roles that osism-ansible provides, such as the cephadm deploy plays and validators, to the osism-ansible runtime (osism/python-osism#2741)

### Dependencies
- next 16.3.6 → 16.3.8 (osism/python-osism#2747, osism/python-osism#2750)
- eslint-config-next 16.3.6 → 16.3.8 (osism/python-osism#2747, osism/python-osism#2750)
- lucide-react 1.48.0 → 1.50.0 (osism/python-osism#2748, osism/python-osism#2756)
- fakeredis 2.38.0 → 2.39.0 (osism/python-osism#2751)
- markupsafe 3.0.3 → 3.0.4 (osism/python-osism#2751)
- mmh3 5.3.0 → 5.3.1 (osism/python-osism#2751)
- platformdirs 4.12.2 → 4.12.3 (osism/python-osism#2751)
- pytz 2026.4 → 2026.5 (osism/python-osism#2751)
- tzdata 2026.4 → 2026.5 (osism/python-osism#2751)
- @tanstack/query-core 5.104.0 → 5.104.1 (osism/python-osism#2755)
- @tanstack/react-query 5.104.0 → 5.104.1 (osism/python-osism#2755)

## [v0.20261001.1] - 2026-10-01

### Dependencies
- openstack-image-manager 0.20260722.0 → 0.20261001.0 (osism/python-osism#2745)

## [v0.20261001.0] - 2026-10-01

### Fixed
- Revert premature Ceph workflow selection by OSISM release, restoring a stable baseline after the change was merged before its dependencies (osism/python-osism#2740)

### Dependencies
- uv 0.11.26 → 0.12.19 (osism/python-osism#2728)
- @types/node 24.13.6 → 24.19.0 (osism/python-osism#2743)
- boto3 1.43.102 → 1.43.103 (osism/python-osism#2742)

## [v0.20260930.0] - 2026-09-30

### Added
- Add `osism get mariadb-backup-host` command to show the host `osism apply mariadb-backup` writes archives to (osism/python-osism#2729)
- Add `--osism-version` and `--ceph-backend` options to `osism apply` to select or override the nutshell Ceph deployment workflow (osism/python-osism#2737)

### Changed
- Replace role dependency trees with explicit execution plans (Run, Sequence, Parallel, Select) to resolve collection selections before scheduling, so excluded roles no longer implicitly promote their children (osism/python-osism#2737)
- Select the nutshell collection's complete Ceph workflow (ceph-ansible or cephadm) based on the OSISM release instead of a fixed root role (osism/python-osism#2737)

### Fixed
- Fix `osism manage project create` and `osism manage project sync` failing with `ModuleNotFoundError` by putting the project manager checkout on PYTHONPATH (osism/python-osism#2735)

### Dependencies
- @tanstack/react-query 5.103.2 → 5.104.0 (osism/python-osism#2733, osism/python-osism#2734)
- uvicorn 0.53.0 → 0.54.0 (osism/python-osism#2727)
- pytest-mock 3.15.1 → 3.16.0 (osism/python-osism#2738)

## [v0.20260928.0] - 2026-09-28

### Dependencies
- @tanstack/react-query 5.103.1 → 5.103.2 (osism/python-osism#2720)
- @types/node 24.13.5 → 24.13.6 (osism/python-osism#2730)
- boto3 1.43.97 → 1.43.102 (osism/python-osism#2731)
- eslint-config-next 16.3.5 → 16.3.6 (osism/python-osism#2724)
- flower 2.1.0 → 2.2.0 (osism/python-osism#2725)
- hiredis 3.4.1 → 3.4.2 (osism/python-osism#2722)
- lucide-react 1.47.0 → 1.48.0 (osism/python-osism#2726)
- next 16.3.5 → 16.3.6 (osism/python-osism#2724)
- sqlmodel 0.0.42 → 0.0.47 (osism/python-osism#2721, osism/python-osism#2723)

## [v0.20260924.0] - 2026-09-24

### Dependencies
- autoprefixer 10.6.0 → 10.6.1 (osism/python-osism#2708)
- lucide-react 1.46.0 → 1.47.0 (osism/python-osism#2713)
- pymysql 1.2.0 → 1.2.3 (osism/python-osism#2712, osism/python-osism#2714)
- ansible.utils 6.1.0 → 6.1.1 (osism/python-osism#2711)
- @tanstack/react-query 5.102.8 → 5.103.1 (osism/python-osism#2709)
- boto3 1.43.92 → 1.43.97 (osism/python-osism#2716)
- @types/node 24.13.4 → 24.13.5 (osism/python-osism#2715)
- eslint 10.10.0 → 10.11.0 (osism/python-osism#2717)
- jc 1.25.7 → 1.26.0 (osism/python-osism#2718)
- multidict 6.9.0 → 6.9.1 (osism/python-osism#2718)
- platformdirs 4.11.11 → 4.11.12 (osism/python-osism#2718)

## [v0.20260920.0] - 2026-09-20

### Added
- Resolve the OpenStack release up front for collection deployments via `--openstack-version`, `OPENSTACK_VERSION`, or the kolla-ansible versions file, and skip collection roles that fall outside the deployed release (osism/python-osism#2688)
- Add synthetic NetBox fixtures and golden files for the SONiC E2E test, removing the dependency on osism/testbed seed data (osism/python-osism@230993c9)
- Add config_db table coverage report for the SONiC E2E golden set via `make sonic-e2e-coverage` (osism/python-osism@b18d5927)
- Document how to run the SONiC E2E golden test in the README (osism/python-osism@b9f53c20)
- Add a Zuul CI job for the SONiC E2E golden test (osism/python-osism#2566)
- Add breakout port generation coverage to the SONiC E2E golden test (osism/python-osism#2567)
- Support declared breakout mode for SONiC devices via a device-level `sonic_parameters.breakout` custom field, taking precedence over inferred breakout detection (osism/python-osism#2568)
- Add SONiC E2E test coverage for port-channel (LAG) config_db generation (osism/python-osism@051ede10)
- Add SONiC E2E test coverage for numbered and unnumbered BGP peering modes (osism/python-osism#2569)
- Add SONiC E2E test coverage for EVPN, VXLAN and multi-VRF config_db generation (osism/python-osism#2570)
- Add unit test gating on full config_db table coverage in the SONiC E2E golden set (osism/python-osism#2571)

### Changed
- Deploy valkey instead of redis for collections on OpenStack release 2025.2 and later (osism/python-osism#2688)

### Fixed
- Print a failed task's output with `osism wait --output` so a failed role's cause is no longer hidden (osism/python-osism#2686)
- `osism apply` now reports a missing Ansible Vault password explicitly instead of failing with a misleading missing-file error (osism/python-osism#2698)
- Register the ceph-rgws validator so `osism validate ceph-rgws` no longer fails with an invalid choice error (osism/python-osism#2700)
- Set `SONIC_BASE_CONFIG_PATH` in the e2e test harness and regenerate golden files against the shipped base config instead of an empty one (osism/python-osism#2707)

### Removed
- Drop the BGP_NEIGHBOR_AF key prefix reference check in the SONiC config validator (osism/python-osism#2703)

### Dependencies
- community.docker 5.2.2 → 5.3.0 (osism/python-osism#2685)
- gitpython 3.1.61 → 3.1.62 (osism/python-osism#2687)
- lucide-react 1.41.0 → 1.46.0 (osism/python-osism#2689, osism/python-osism#2690, osism/python-osism#2693, osism/python-osism#2697, osism/python-osism#2705)
- fakeredis 2.37.1 → 2.38.0 (osism/python-osism#2691)
- react and react-dom 19.2.8 → 19.3.0 (osism/python-osism#2692)
- autoprefixer 10.5.5 → 10.6.0 (osism/python-osism#2694, osism/python-osism#2701)
- boto3 1.43.88 → 1.43.92 (osism/python-osism#2696)
- @types/node 24.13.3 → 24.13.4 (osism/python-osism#2695)
- next and eslint-config-next 16.3.4 → 16.3.5 (osism/python-osism#2699)
- tailwind-merge 3.6.0 → 3.7.0 (osism/python-osism#2702)
- uvicorn 0.52.4 → 0.53.0 (osism/python-osism#2706)

## [v0.20260909.0] - 2026-09-09

### Added
- Install OpenStack CLI per-service plugins so `osism openstack` command groups like loadbalancer, dns, baremetal, share, and coe are available (osism/python-osism#2622)
- Add `--raid`/`--no-raid` options to `osism baremetal clean` and create the raid configuration after cleaning per node (osism/python-osism#2609)
- Report what a stalled task last did while `osism wait` is waiting for it, including line count and time since last output (osism/python-osism#2624)
- Validate leafref references encoded in composite ConfigDB row keys (e.g. port channel, VLAN and BGP membership), significantly extending SONiC ConfigDB cross-table validation coverage (osism/python-osism#2626)
- Validate shipped SONiC ConfigDB artifacts in CI so validator regressions are caught at PR time (osism/python-osism#2626)
- Add documentation on how SONiC ConfigDB validation works and what it does not check (osism/python-osism#2626)
- Validate BGP_NEIGHBOR_AF key references against BGP_NEIGHBOR entries in sonic config validation (osism/python-osism#2619)

### Changed
- Replace remaining registry.osism.cloud references with registry.osism.tech (osism/python-osism#2623)
- Scope the SONiC LAG member IP fallback to the SVI lookup and let lookup errors surface as warnings instead of being swallowed (osism/python-osism#2606)
- Pin vendored SONiC YANG models to a fixed upstream commit instead of tracking master (osism/python-osism#2626)
- Replace `clean --raid`/`--no-raid` booleans with `--raid {delete,keep,recreate}`, giving separate modes for deleting, keeping, or rebuilding a node's RAID configuration, with `recreate` refusing named nodes that have nothing to build and skipping such nodes under `--all` (osism/python-osism#2633)

### Fixed
- Resolve BGP peer addresses for port channels through LAG member ports and exclude untagged VLAN port channels from BGP neighbor configuration in SONiC (osism/python-osism#2606)
- Abort the task chain when an Ansible play fails instead of continuing to dispatch dependent roles (osism/python-osism@a2103e9a)
- Return a proper exit code from `handle_collection` so chained `osism apply` segments after a successful collection are no longer skipped (osism/python-osism#2630)
- Honor non-leafref (plain) arms in YANG union leafrefs during SONiC config validation, fixing false-positive dangling-reference errors on fields like `BGP_NEIGHBOR.local_addr` and `PFC_WD.ifname` (osism/python-osism#2626)
- Accept ConfigDB leaf-lists written as a single delimited string (e.g. `PORT.adv_speeds`) instead of rejecting them as invalid lists (osism/python-osism#2626)
- Skip SONiC ConfigDB tables (MGMT_PORT, SYSLOG_SERVER) where vendored YANG models diverge from the platform's actual implementation (osism/python-osism#2626)
- Quote shell metacharacters in ansible task arguments to prevent syntax errors, e.g. with tempest regex values containing parentheses (osism/python-osism#2629)
- Keep BGP_NEIGHBOR_AF admin_status validated as true/false to match the platform's frr-mgmt-framework schema and frrcfgd, instead of the community YANG up/down enum that frrcfgd silently ignores (osism/python-osism#2654)
- Ensure the sonic config validator reports non-string row keys in single-key tables instead of raising an exception (osism/python-osism#2619)
- Route kolla-facts, kolla-gather-facts and kolla-certificates to kolla-ansible instead of osism-ansible, and gather facts in the kolla-ansible runtime to keep its fact cache from expiring (osism/python-osism#2670)
- Preserve proxy and CA bundle environment variables for ignore_env commands such as the OpenStack image, flavor and project managers (osism/python-osism#2683)

### Dependencies
- ansible.utils 6.0.3 → 6.1.0 (osism/python-osism#2601)
- boto3 1.43.61 → 1.43.88 (osism/python-osism#2593, osism/python-osism#2603, osism/python-osism#2614, osism/python-osism#2655, osism/python-osism#2678)
- community.docker 5.2.1 → 5.2.2 (osism/python-osism#2599)
- eslint 10.8.0 → 10.10.0 (osism/python-osism#2598, osism/python-osism#2617, osism/python-osism#2637, osism/python-osism#2681)
- gitpython 3.1.58 → 3.1.61 (osism/python-osism#2585, osism/python-osism#2640, osism/python-osism#2665)
- hiredis 3.4.0 → 3.4.1 (osism/python-osism#2595)
- lucide-react 1.28.0 → 1.41.0 (osism/python-osism#2592, osism/python-osism#2596, osism/python-osism#2600, osism/python-osism#2611, osism/python-osism#2634, osism/python-osism#2656, osism/python-osism#2669, osism/python-osism#2672, osism/python-osism#2677)
- netbox-manager 0.20260614.0 → 0.20260810.0 (osism/python-osism#2597)
- postcss 8.5.25 → 8.5.28 (osism/python-osism#2591, osism/python-osism#2676)
- typescript 6.0.3 → 7.0.2 (osism/python-osism#2450)
- next 16.3.0 → 16.3.4 (osism/python-osism#2604, osism/python-osism#2616, osism/python-osism#2638, osism/python-osism#2671)
- uvicorn 0.52.1 → 0.52.4 (osism/python-osism#2602, osism/python-osism#2612)
- setuptools 83.0.0 → 84.0.0 (osism/python-osism#2605)
- redfish 3.3.7 → 3.4.0 (osism/python-osism#2607, osism/python-osism#2615, osism/python-osism#2641)
- flower 2.0.1 → 2.1.0 (osism/python-osism#2608)
- sushy 5.12.0 → 5.13.0 (osism/python-osism#2613)
- fakeredis 2.37.0 → 2.37.1 (osism/python-osism#2610)
- eslint-config-next 16.3.1 → 16.3.2 (osism/python-osism#2616)
- @tanstack/react-query 5.101.4 → 5.102.8 (osism/python-osism#2625, osism/python-osism#2627, osism/python-osism#2636, osism/python-osism#2639, osism/python-osism#2647)
- @types/react-dom 19.2.4 → 19.2.7 (osism/python-osism#2628, osism/python-osism#2675)
- cliff 4.15.0 → 4.16.0 (osism/python-osism#2635)
- keystoneauth1 5.15.0 → 5.17.0 (osism/python-osism#2643, osism/python-osism#2666)
- axios 1.19.0 → 1.20.0 (osism/python-osism#2642)
- websockets 17.0.1 → 17.1 (osism/python-osism#2646)
- python-octaviaclient 3.14.0 → 3.15.0 (osism/python-osism#2653)
- python-cloudkittyclient 6.1.0 → 6.2.0 (osism/python-osism#2652)
- python-mistralclient 6.2.0 → 6.3.0 (osism/python-osism#2650)
- python-ironicclient 6.2.0 → 6.3.0 (osism/python-osism#2644)
- python-masakariclient 8.8.0 → 8.9.0 (osism/python-osism#2649)
- python-glanceclient 4.12.0 → 4.13.0 (osism/python-osism#2648)
- python-neutronclient 13.0.0 → 14.0.0 (osism/python-osism#2645)
- python-keystoneclient 5.8.0 → 6.0.0 (osism/python-osism#2657)
- python-magnumclient 4.11.0 → 5.0.0 (osism/python-osism#2662)
- python-novaclient 18.13.0 → 18.13.1 (osism/python-osism#2659)
- python-troveclient 8.10.0 → 8.11.0 (osism/python-osism#2661)
- python-barbicanclient 7.5.0 → 7.6.0 (osism/python-osism#2660)
- python-watcherclient 4.10.0 → 4.11.0 (osism/python-osism#2664)
- osc-placement 4.9.0 → 4.9.1 (osism/python-osism#2658)
- sqlmodel 0.0.39 → 0.0.42 (osism/python-osism#2668)
- python-manilaclient 6.2.0 → 6.3.0 (osism/python-osism#2667)
- python-swiftclient 4.10.0 → 4.11.0 (osism/python-osism#2663)
- python-cinderclient 9.9.0 → 9.10.0 (osism/python-osism#2673)
- @eslint/eslintrc 3.3.6 → 3.3.7 (osism/python-osism#2674)
- huey 3.3.4 → 3.4.0 (osism/python-osism#2679)
- autoprefixer 10.5.4 → 10.5.5 (osism/python-osism#2680)
- openstacksdk 4.17.0 → 4.20.0 (osism/python-osism#2581)
- python-openstackclient 10.2.1 → 10.3.0 (osism/python-osism#2651)

## [v0.20260808.0] - 2026-08-08

### Added
- SONiC config-generation E2E golden test with a NetBox docker compose fixture (osism/python-osism#2565)

### Changed
- Add integration tests validating RabbitMQ node interface resolution against real Ansible, wired into CI (osism/python-osism#2577)

### Fixed
- Rabbitmq node address lookup now keeps dots in interface fact keys instead of mangling them, fixing lookups for VLAN interfaces such as bond0.100 (osism/python-osism#2575)
- Narrowed the secrets-file existence mock in rabbitmq tests so it no longer interferes with ansible's own file checks (osism/python-osism#2576)
- Resolve RabbitMQ node internal_interface through Ansible host-context templating instead of a hand-written resolver, correctly handling all Jinja2 expression shapes (osism/python-osism#2578, osism/python-osism@9f78dc2)
- Honour the console_interface fallback when internal_interface is unset while resolving RabbitMQ node addresses (osism/python-osism#2579)
- Resolve RabbitMQ node addresses via a controller-side Ansible action plugin, fixing failures when the target host's Python interpreter does not exist on the controller (osism/python-osism#2588)

### Dependencies
- sushy 5.11.1 → 5.12.0 (osism/python-osism#2582)
- next 16.2.12 → 16.3.0 (osism/python-osism#2584)
- eslint-config-next 16.2.12 → 16.3.0 (osism/python-osism#2584)
- gitpython 3.1.57 → 3.1.58 (osism/python-osism#2587)
- huey 3.3.2 → 3.3.4 (osism/python-osism#2586, osism/python-osism#2589)

## [v0.20260806.0] - 2026-08-06

### Added
- Add integration tests for the Ansible Vault password round trip (osism/python-osism#2547)
- Add integration tests for the Redis semaphore (osism/python-osism#2548)
- Add integration tests for Celery error, state and revoke paths (osism/python-osism#2550)
- Add integration tests for the Ansible facts freshness check (osism/python-osism#2549)
- Add integration tests for the EventBridge pub/sub round trip (osism/python-osism#2551)
- Add `--metadata-only` parameter to `baremetal clean` to erase only disk metadata without deleting the RAID configuration, as a workaround for hardware where secure erase fails (osism/python-osism#2552)
- Add a SONiC config-generation E2E golden-test harness with coverage-loss guarding on golden regeneration (osism/python-osism@f3c6e59, osism/python-osism#2564)

### Changed
- Read the Ansible Vault keyfile path from the settings module, configurable via the ANSIBLE_VAULT_KEYFILE environment variable (osism/python-osism#2547)
- Guard the integration test suite against running against the default Redis database (osism/python-osism#2547)
- Allow EventBridge to publish and subscribe on a configurable channel instead of a hardcoded one (osism/python-osism#2551)
- Make the SONiC port_config path configurable via SONIC_PORT_CONFIG_PATH (osism/python-osism#2563)
- Make the SONiC config generator's base config path configurable via `SONIC_BASE_CONFIG_PATH`, warn instead of silently continuing when it is missing, guard against owned-table content in the shipped base config, and clarify the base config ownership documentation (osism/python-osism#2561)

### Fixed
- Avoid building the SNMP vault client for devices without encrypted secrets, preventing spurious error logs (osism/python-osism#2557)
- Fix malformed ansible_facts log entries to include the key, value and traceback (osism/python-osism#2549)
- Refuse SONiC breakouts that would claim ports already used by other interfaces (osism/python-osism#2560)

### Dependencies
- prompt-toolkit 3.0.52 → 3.0.53 (osism/python-osism#2531)
- postcss 8.5.23 → 8.5.25 (osism/python-osism#2537, osism/python-osism#2539)
- uvicorn 0.51.0 → 0.52.1 (osism/python-osism#2538, osism/python-osism#2558)
- axios 1.18.1 → 1.19.0 (osism/python-osism#2540)
- websockets 16.1.1 → 17.0.1 (osism/python-osism#2541, osism/python-osism#2554)
- lucide-react 1.27.0 → 1.28.0 (osism/python-osism#2542)
- @types/react 19.2.17 → 19.2.18 (osism/python-osism#2544)
- @types/react-dom 19.2.3 → 19.2.4 (osism/python-osism#2544)
- boto3 1.43.55 → 1.43.61 (osism/python-osism#2543, osism/python-osism#2546)
- fastapi 0.139.2 → 0.141.1 (osism/python-osism#2545)
- huey 3.3.0 → 3.3.2 (osism/python-osism#2553, osism/python-osism#2555)

## [v0.20260729.0] - 2026-07-29

### Fixed
- Fix SONiC config generator to regenerate default VRF entries (VRF, BGP_GLOBALS, BGP_GLOBALS_AF, BGP_GLOBALS_ROUTE_ADVERTISE, ROUTE_REDISTRIBUTE), restoring EVPN route advertisement for the default VRF (osism/python-osism#2516)

### Dependencies
- @tanstack/react-query 5.101.2 → 5.101.4 (osism/python-osism#2508, osism/python-osism#2514)
- boto3 1.43.50 → 1.43.55 (osism/python-osism#2523)
- eslint 10.7.0 → 10.8.0 (osism/python-osism#2526)
- eslint-config-next 16.2.10 → 16.2.11 (osism/python-osism#2512)
- fakeredis 2.36.2 → 2.37.0 (osism/python-osism#2520)
- gitpython 3.1.52 → 3.1.57 (osism/python-osism#2510, osism/python-osism#2517, osism/python-osism#2521, osism/python-osism#2529)
- huey 3.2.1 → 3.3.0 (osism/python-osism#2519)
- lucide-react 1.25.0 → 1.27.0 (osism/python-osism#2522, osism/python-osism#2528)
- nextjs monorepo 16.2.11 → 16.2.12 (osism/python-osism#2527)
- postcss 8.5.20 → 8.5.23 (osism/python-osism#2511, osism/python-osism#2518, osism/python-osism#2524)
- react 19.2.7 → 19.2.8 (osism/python-osism#2513)
- react-dom 19.2.7 → 19.2.8 (osism/python-osism#2513)
- redfish 3.3.6 → 3.3.7 (osism/python-osism#2525)

## [v0.20260723.0] - 2026-07-23

### Added
- Add regression test guarding run_ansible argument word-splitting to prevent breaking multi-token CLI arguments (osism/python-osism#2499)
- Add unit test coverage for the RabbitMQ 3-to-4 migration command (osism/python-osism#2481)
- Improve test coverage for octavia, amphora, loadbalancer, compute, and volume commands (osism/python-osism#2481)
- Extend unit tests for status and report commands (osism/python-osism#2481)
- Add manage command wiring tests and extend vault command tests (osism/python-osism#2481)
- Add unit tests for workflow commands (apply, check, compose, sync, get, log, console, validate, wait) (osism/python-osism#2480)
- Add unit tests for the RabbitMQ notification listener covering event handling, exchange discovery and OSISM API delivery retries (osism/python-osism#2473)
- Add unit test coverage for the WebSocket manager and event bridge services (osism/python-osism#2460)
- Add unit tests for OSISM API HTTP and WebSocket endpoints (osism/python-osism#2485)
- Add unit tests for the netbox and sonic command modules (osism/python-osism#2487)

### Fixed
- Close the failed Redis subscriber before reconnecting instead of leaking it and closing the freshly created replacement in its place (osism/python-osism#2460)
- Route Redis subscriber get_message failures through the same bounded retry back-off as subscribe failures instead of busy-looping on a closed subscriber (osism/python-osism#2460)
- Marshal bridged events onto the broadcaster's event loop so they are delivered reliably instead of running on an unsynchronized private event loop (osism/python-osism#2460)
- Baremetal commands now return a non-zero exit code when node operations such as validation, deployment, config drive creation, provisioning, burn-in, cleaning, maintenance, power state changes or deletion fail (osism/python-osism#2486)
- Redfish list command now reports "No valid columns specified" for JSON output when the column selection matches no known columns, matching the table output behavior (osism/python-osism#2486)
- Return 500 instead of 404 for unparsable inventory in hostvars endpoints (osism/python-osism#2485)
- Count only actually searched hosts in inventory search response (osism/python-osism#2485)
- Reject non-positive limit values in inventory search endpoint (osism/python-osism#2485)
- Classify SSL errors before connection errors in NetBox sync and instance checks (osism/python-osism#2487)
- Return failure when SONiC configuration reload fails (osism/python-osism#2487)

### Dependencies
- ara 1.7.5 → 1.8.0 (osism/python-osism#2475)
- postcss 8.5.19 → 8.5.20 (osism/python-osism#2502)
- openstack-flavor-manager 0.20260614.0 → 0.20260722.0 (osism/python-osism#2503)
- openstack-image-manager 0.20260714.0 → 0.20260722.0 (osism/python-osism#2504)
- next 16.2.10 → 16.2.11 (osism/python-osism#2505)
- actions/setup-python v6 → v7 (osism/python-osism#2506)

## [v0.20260721.0] - 2026-07-21

### Added
- Add `osism openstack` passthrough command that forwards subcommands to the OpenStack CLI, with python-openstackclient declared as a runtime dependency and unit tests covering the command (osism/python-osism#2392)
- Add Celery/Redis integration test suite (task round-trip, worker visibility, Redis streams, distributed locking) and a Zuul job to run it in CI (osism/python-osism#2369)
- Add integration tests for inventory facts API endpoints (osism/python-osism#2411)
- Add UUID column to `osism baremetal list` output so nodes can be cross-referenced with Ironic logs (osism/python-osism#2415)
- Add `osism reset facts` command to clear the cached Ansible facts cache, with `--limit` scoping to specific hosts/groups and validation rejecting an empty limit (osism/python-osism#2389)
- Add unit tests for the osism console-script entry point (osism/python-osism#2382)
- Add unit tests for the conductor Redfish module (osism/python-osism#2341)
- Restrict SONiC SNMP and gNMI access to the OOB network via per-device control-plane ACLs (osism/python-osism#2338)
- Add unit tests for conductor ironic sync orchestrators (osism/python-osism#2367)
- Add unit tests for ironic.py pure helpers covering hostname/AS derivation, metalbox IP lookups, template rendering, and node attribute preparation (osism/python-osism#2342)
- Add integration tests for the OpenStack events WebSocket endpoint and a pytest-timeout test dependency (osism/python-osism#2412)
- Add unit tests for osism.utils.ssh known_hosts maintenance helpers (osism/python-osism#2350)
- Add unit tests for RedisSemaphore, create_redlock, create_netbox_semaphore and task-lock helpers in osism/utils (osism/python-osism#2349)
- Add unit tests for the Celery task helpers in osism/tasks/__init__.py (osism/python-osism#2434)
- Add unit tests for the ansible, ceph, kolla, kubernetes and reconciler task wrappers (osism/python-osism#2438)
- Create per-device SONiC ZTP firmware symlink derived from `sonic_parameters.version`, reconciled on every sync and removed when the version is cleared (osism/python-osism#2427)
- Octavia amphora image import now falls back to aria2 + glance-direct when the web-download stalls, with a single web-download attempt and a longer task timeout to accommodate the fallback (osism/python-osism#2462)
- Add unit tests for OpenStack task helpers, baremetal/NetBox getters and manager tasks (osism/python-osism#2459)
- Add unit tests for API helper functions and Pydantic models in osism/api.py (osism/python-osism#2463)
- Add unit tests for task lifecycle CLI commands (osism/python-osism#2464)

### Changed
- Derive Celery broker and result backend URLs from Redis settings, with `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` environment variable overrides, and fix `task_track_started` being a truthy tuple instead of a boolean (osism/python-osism#2369)
- Restrict SONiC control-plane SSH access to the device's OOB management subnet via a generated CTRLPLANE ACL, closing a gap where front-panel interfaces could reach TCP/22 (osism/python-osism#2337)

### Fixed
- Exclude localhost from Ansible facts freshness check to prevent permanent stale warnings (osism/python-osism#2409)
- Fix project-board automation for fork pull requests (osism/python-osism#2416)
- Pin CycloneDX SBOM spec version to 1.6 for DependencyTrack compatibility (osism/python-osism#2417)
- Make `RedisSemaphore.acquire` atomic to close a race that let more clients than `maxsize` hold the semaphore under concurrent load (osism/python-osism#2419)
- Report SSH known_hosts cleanup as failed when ssh-keygen exits with a non-zero status (osism/python-osism#2350)
- Acquire the lock in run_command when locking is enabled, matching run_ansible_in_environment (osism/python-osism#2434)
- Detect the ProxySQL-sharded MariaDB superuser at connect time so `status` and `loadbalancer` commands authenticate correctly on ProxySQL clusters (osism/python-osism#2439)
- Drain reconciler subprocess stdout to prevent a deadlock when `/run.sh` output exceeds the pipe buffer (osism/python-osism#2440)
- Fix `redfish list` connecting with empty credentials due to an unpacked tuple in conductor Redfish credential/address lookup (osism/python-osism#2430)
- Use auth-priv for SONiC SNMP group access to match the auth-priv user accounts (osism/python-osism#2445)
- NetBox set_maintenance, set_provision_state and set_power_state tasks now return False when a device update fails instead of always reporting success (osism/python-osism#2458)
- Query IP addresses via the NetBox ipam.ip_addresses endpoint instead of the non-existent dcim.addresses (osism/python-osism#2458)
- Match the NetBox 'primary' filter keyword as a whole instead of as a substring, so filters like a site named 'primary-region' no longer select the primary instance (osism/python-osism#2458)
- Default `manage images --cloud` to the `admin` profile shipped by cfg-cookiecutter's clouds.yml so a bare `osism manage images` no longer fails with a missing-cloud error (osism/python-osism#2472)
- Skip RabbitMQ hosts that fail address resolution instead of discarding addresses already collected for other hosts (osism/python-osism#2352)
- Abort OpenStack manager commands (image manager, project manager) when cloud environment setup fails instead of running without credentials, and fix a crash when `--images` is passed without a value (osism/python-osism#2459)
- Mask secrets nested in lists in API inventory output (osism/python-osism#2463)
- Reject unknown service types in osism service instead of exiting silently (osism/python-osism#2464)
- Reject unknown worker types in osism worker instead of producing malformed commands (osism/python-osism#2464)
- Forward option-like arguments correctly in osism configuration sync (osism/python-osism#2464)
- Pass the log format string to handle_task in osism configuration sync (osism/python-osism#2464)
- Unpack the task id in osism task revoke (osism/python-osism#2464)
- Check the task lock before starting the deprecated reconciler runner (osism/python-osism#2464)
- Normalize NetBox interface speeds to Mbps at collection time and in SONiC breakout detection, fixing invalid port configurations for interfaces with explicitly set speeds (osism/python-osism#2479)
- Fix SONiC breakout detection dropping 4x10G breakouts on EthernetX-named interfaces by unifying the speed-to-mode mapping used by both NetBox and SONiC detection paths (osism/python-osism#2488)
- Prevent native low-speed switch ports from being misdetected as SONiC EthernetN breakouts by gating detection on port topology (osism/python-osism#2497)

### Removed
- Drop next-generation mariadb, rabbitmq, and loadbalancer roles ("-ng" variants) in favor of the regular role names (osism/python-osism#2446)

### Dependencies
- @eslint/eslintrc 3.3.5 → 3.3.6 (osism/python-osism#2461)
- @tanstack/react-query 5.101.0 → 5.101.2 (osism/python-osism#2414, osism/python-osism#2425)
- @types/node 24.13.2 → 24.13.3 (osism/python-osism#2453)
- ansible-core 2.19.3 → 2.19.11 (osism/python-osism#2476)
- ansible.posix 2.2.0 → 2.2.2 (osism/python-osism#2432, osism/python-osism#2471)
- ansible.utils 6.0.2 → 6.0.3 (osism/python-osism#2390)
- autoprefixer 10.5.0 → 10.5.4 (osism/python-osism#2418, osism/python-osism#2484, osism/python-osism#2490)
- axios 1.18.0 → 1.18.1 (osism/python-osism#2413)
- boto3 1.43.29 → 1.43.50 (osism/python-osism#2384, osism/python-osism#2393, osism/python-osism#2421, osism/python-osism#2436, osism/python-osism#2454, osism/python-osism#2492)
- cliff 4.14.0 → 4.15.0 (osism/python-osism#2457)
- clustershell 1.9.3 → 1.10.1 (osism/python-osism#2442, osism/python-osism#2493)
- deepdiff 8.6.2 → 9.1.0 (osism/python-osism#2322)
- docker 7.1.0 → 7.2.0 (osism/python-osism#2451)
- eslint 10.5.0 → 10.7.0 (osism/python-osism#2423, osism/python-osism#2465)
- eslint-config-next 16.2.9 → 16.2.10 (osism/python-osism#2431)
- fastapi 0.137.0 → 0.139.2 (osism/python-osism#2385, osism/python-osism#2394, osism/python-osism#2422, osism/python-osism#2437, osism/python-osism#2494)
- ghcr.io/astral-sh/uv 0.11.21 → 0.11.26 (osism/python-osism#2399, osism/python-osism#2441)
- gitpython 3.1.50 → 3.1.52 (osism/python-osism#2469, osism/python-osism#2489)
- hiredis 3.3.1 → 3.4.0 (osism/python-osism#2351)
- huey 2.6.0 → 3.2.1 (osism/python-osism#2323, osism/python-osism#2435, osism/python-osism#2452)
- jc 1.25.6 → 1.25.7 (osism/python-osism#2397)
- keystoneauth1 5.14.0 → 5.15.0 (osism/python-osism#2443)
- kubernetes 33.1.0 → 36.0.3 (osism/python-osism#2324, osism/python-osism#2477)
- lucide-react 0.577.0 → 1.25.0 (osism/python-osism#2159, osism/python-osism#2495)
- next 16.2.9 → 16.2.10 (osism/python-osism#2431)
- openstack-flavor-manager 0.20260227.0 → 0.20260614.0 (osism/python-osism#2379)
- openstack-image-manager 0.20260227.0 → 0.20260714.0 (osism/python-osism#2424, osism/python-osism#2466)
- openstacksdk 4.10.0 → 4.17.0 (osism/python-osism#2292)
- paramiko 4.0.0 → 5.0.0 (osism/python-osism#2410)
- postcss 8.5.15 → 8.5.19 (osism/python-osism#2426, osism/python-osism#2468, osism/python-osism#2470, osism/python-osism#2474)
- pynetbox 7.7.0 → 7.8.0 (osism/python-osism#2398)
- pytest 9.1.0 → 9.1.1 (osism/python-osism#2408)
- pytest-cov 6.3.0 → 7.1.0 (osism/python-osism#2386)
- python 3.13 → 3.14 (osism/python-osism#1917)
- python-openstackclient 9.0.0 → 10.2.1 (osism/python-osism#2395)
- redfish 3.3.5 → 3.3.6 (osism/python-osism#2496)
- setuptools 82.0.1 → 83.0.0 (osism/python-osism#2467)
- sqlmodel 0.0.38 → 0.0.39 (osism/python-osism#2420)
- sushy 5.11.0 → 5.11.1 (osism/python-osism#2433)
- tailwindcss 4.3.1 → 4.3.3 (osism/python-osism#2429, osism/python-osism#2491)
- typescript 5.9.3 → 6.0.3 (osism/python-osism#2162)
- uvicorn 0.49.0 → 0.51.0 (osism/python-osism#2444, osism/python-osism#2447, osism/python-osism#2448, osism/python-osism#2449)
- websockets 16.0 → 16.1.1 (osism/python-osism#2456, osism/python-osism#2498)

## [v0.20260615.0] - 2026-06-15

### Changed
- Enforce per-key merge ownership for co-owned SONiC ACL_TABLE/ACL_RULE config tables so control-plane helpers (SSH, SNMP, gNMI) can no longer clobber each other's entries (osism/python-osism#2370)
- Document the two SONiC config ownership regimes: table-level ownership for config_db.json and partitioned key ownership for the NetBox device local context data (osism/python-osism#2371)

### Dependencies
- boto3 1.43.28 → 1.43.29 (osism/python-osism#2372)
- tailwindcss 4.3.0 → 4.3.1 (osism/python-osism#2373)
- axios 1.17.0 → 1.18.0 (osism/python-osism#2374)
- fastapi 0.136.3 → 0.137.0 (osism/python-osism#2375)
- netbox-manager 0.20260322.0 → 0.20260614.0 (osism/python-osism#2376)
- uvicorn 0.48.0 → 0.49.0 (osism/python-osism#2377)
- eslint 10.4.1 → 10.5.0 (osism/python-osism#2378)
- pytest 9.0.3 → 9.1.0 (osism/python-osism#2380)
- tanstack-query 5.100.14 → 5.101.0 (osism/python-osism#2381)

## [v0.20260612.0] - 2026-06-12

### Added
- Add unit tests for osism/utils connection initialization helpers (osism/python-osism#2247)
- Enforce cross-table leafref references in SONiC ConfigDB validator (osism/python-osism#2257)
- Automatically add opened issues and pull requests to project board (osism/python-osism#2262)
- Add erase_devices_metadata step to baremetal deploy (osism/python-osism#2263)
- Add `--refresh-host-key` option to SONiC SSH commands to refresh known_hosts entries after switch redeployment (osism/python-osism#2266)
- Add unit tests for task output streaming, task revocation, and ansible vault/facts helpers (osism/python-osism#2298)
- Add unit tests for conductor SONiC BGP, VLAN, Loopback, and VRF config generator helpers (osism/python-osism#2223)
- Add support for BGP IPv6 neighbors on VLAN interfaces, with dual-stack peer detection and address-family gating (osism/python-osism#2328)
- Add unit tests for the SONiC exporter and sync orchestrator modules (osism/python-osism#2333)
- Add SONiC port_config file for DellEMC-S5212f-P-25G and a supported vendor list (osism/python-osism#2325)

### Changed
- Replace sonic-yang-mgmt/libyang-based SONiC config validation with generated Pydantic schemas, dropping the --yang-dir flag and SONIC_YANG_MODELS_DIR setting (osism/python-osism#2253)
- Add docker_insecure_registries for metalbox to baremetal deploy playbook (osism/python-osism#2265)
- Pin pipenv in CI via the ensure-pipenv role and regenerate Pipfile.lock (osism/python-osism#2251)
- Vault view command now shows plain content with a warning for non-encrypted files and propagates the ansible-vault exit code (osism/python-osism#2275)
- Enforce SONiC config table ownership statically so an unclassified table can no longer bypass the ownership model (osism/python-osism#2339)

### Fixed
- Prevent SONiC config generation from raising a `KeyError` on devices with connected ports, Loopback0 routes, or VRFs with VNI when `/etc/sonic/config_db.json` is missing or sparse (osism/python-osism#2237)
- Preserve pre-existing `STATIC_ROUTE` entries when writing the out-of-band management default route during SONiC config generation (osism/python-osism#2237)
- Decouple `FACTS_MAX_AGE` default from `GATHER_FACTS_SCHEDULE` so disabling the periodic gather schedule no longer marks all facts as stale (osism/python-osism#2250)
- Fix updating target_raid_config during ironic sync (osism/python-osism#2263)
- Avoid shell=True in vault view and decrypt subprocess calls to prevent shell injection via crafted file paths (osism/python-osism#2280)
- Propagate ansible-vault exit code from the vault decrypt command (osism/python-osism#2280)
- Handle missing path argument in vault view and decrypt commands instead of raising a TypeError (osism/python-osism#2280)
- Fix kbps to Mbps speed conversion and add 4x10G breakout mode handling for missing SONiC breakout ports (osism/python-osism#2246)
- Retry SSH connection setup with a configurable retry count to fix intermittent "Permission denied (publickey)" errors on cold connection setup (osism/python-osism#2282)
- Fix cloudpod flavors hw_rng:allowed property to use uppercase True as required by the SCS flavor standard test (osism/python-osism#2300)
- Fix task output timeout casting from environment variable, a Redis connection leak on timeout, and rc=0 being dropped when finishing task output (osism/python-osism#2298)
- Enforce config_db.json table ownership in the SONiC config generator so stale entries removed from NetBox no longer survive config regeneration (osism/python-osism#2297)
- Guard SONiC BGP configuration against empty interface IP mappings to prevent errors when checking connected interfaces (osism/python-osism#2223)
- Return non-zero exit code from `osism get hostvars`/`osism get hosts` when the inventory query fails (osism/python-osism#2313)
- CLI commands now return a non-zero exit code on failed resource lookups, precondition and operational failures, invalid arguments, task-wait timeouts, inventory query failures, and unconfirmed destructive `--all` operations across the reconciler, validate, netbox, report and wait commands, instead of silently reporting success (osism/python-osism#2331)
- Fix SONiC config sync silently deleting sibling NetBox local context keys (e.g. frr_parameters, netplan_parameters) by owning and diffing only the sonic_config key (osism/python-osism#2333)
- Create SONiC config journal entry only after a successful device save (osism/python-osism#2333)
- Write SONiC config exports atomically to avoid truncating the previous export on a failed write (osism/python-osism#2333)
- Reconcile the SONiC hostname symlink independently of config changes and guard against hostname equal to serial number (osism/python-osism#2333)
- Always clean up caches and finish task output in SONiC sync, even on early returns or per-device failures (osism/python-osism#2333)
- Raise on SONiC persistence failures instead of reporting no change (osism/python-osism#2333)

### Removed
- Remove unused NetBox-crawl NTP server lookup from SONiC config generation (osism/python-osism#2237)
- Drop unused sonic-yang-mgmt dependency (osism/python-osism#2327)

### Dependencies
- ansible-runner 2.4.2 → 2.4.3 (osism/python-osism#2143)
- ansible.posix 2.1.0 → 2.2.0 (osism/python-osism#2286)
- autoprefixer 10.4.27 → 10.5.0 (osism/python-osism#2249)
- axios 1.13.6 → 1.17.0 (osism/python-osism#2256, osism/python-osism#2348)
- boto3 1.43.1 → 1.43.28 (osism/python-osism#2245, osism/python-osism#2264, osism/python-osism#2278, osism/python-osism#2294, osism/python-osism#2301, osism/python-osism#2304, osism/python-osism#2310, osism/python-osism#2334)
- cliff 4.13.3 → 4.14.0 (osism/python-osism#2287)
- community.docker 5.0.6 → 5.2.1 (osism/python-osism#2259, osism/python-osism#2305)
- date-fns 4.1.0 → 4.4.0 (osism/python-osism#2288, osism/python-osism#2307)
- eslint 10.1.0 → 10.4.1 (osism/python-osism#2274, osism/python-osism#2311)
- eslint-config-next 16.2.4 → 16.2.7 (osism/python-osism#2271, osism/python-osism#2316)
- fastapi 0.136.1 → 0.136.3 (osism/python-osism#2303)
- ghcr.io/astral-sh/uv 0.10.8 → 0.11.21 (osism/python-osism#2085, osism/python-osism#2270, osism/python-osism#2273, osism/python-osism#2306, osism/python-osism#2315, osism/python-osism#2346)
- gitpython 3.1.47 → 3.1.50 (osism/python-osism#2242, osism/python-osism#2269)
- keystoneauth1 5.13.1 → 5.14.0 (osism/python-osism#2289)
- netbox.netbox 3.22.0 → 3.23.0 (osism/python-osism#2291)
- next 16.2.4 → 16.2.9 (osism/python-osism#2271, osism/python-osism#2316, osism/python-osism#2347)
- postcss 8.5.13 → 8.5.15 (osism/python-osism#2255, osism/python-osism#2285)
- pymysql 1.1.3 → 1.2.0 (osism/python-osism#2295)
- pynetbox 7.6.1 → 7.7.0 (osism/python-osism#2296)
- pytest-cov 6.0.0 → 6.3.0 (osism/python-osism#2299)
- pytest-mock 3.14.0 → 3.15.1 (osism/python-osism#2308)
- react 19.2.4 → 19.2.7 (osism/python-osism#2248, osism/python-osism#2272, osism/python-osism#2317)
- react-dom 19.2.4 → 19.2.7 (osism/python-osism#2248, osism/python-osism#2272, osism/python-osism#2317)
- sushy 5.10.0 → 5.11.0 (osism/python-osism#2309)
- tabulate 0.9.0 → 0.10.0 (osism/python-osism#2318)
- tailwind-merge 3.5.0 → 3.6.0 (osism/python-osism#2319)
- tailwindcss 4.2.4 → 4.3.0 (osism/python-osism#2321)
- uvicorn 0.42.0 → 0.48.0 (osism/python-osism#2320)
- @tanstack/react-query 5.100.6 → 5.100.14 (osism/python-osism#2244, osism/python-osism#2284, osism/python-osism#2302)
- @types/node 24.12.2 → 24.13.2 (osism/python-osism#2268, osism/python-osism#2276, osism/python-osism#2336, osism/python-osism#2344)
- @types/react 19.2.14 → 19.2.17 (osism/python-osism#2293, osism/python-osism#2335)

## [v0.20260502.0] - 2026-05-02

### Added
- Add unit tests for SONiC interface cache locking, connection recovery, alias-based port extraction, and the openstack-core dependency chain (osism/python-osism#2239)

### Changed
- Remove unreachable dead code in SONiC device grouping and port-channel detection (osism/python-osism#2239)

### Fixed
- Retry image marker and checksum fetches in `osism manage image` commands to avoid failures from transient S3 error responses (osism/python-osism#2216)
- Fix `KeyError` in `deep_compare` when a nested key is missing from the current-state config (osism/python-osism#2239)
- Recover per-interface instead of aborting the whole device when SONiC connected-interface detection fails on one interface (osism/python-osism#2239)
- Fix SONiC port number extraction for `Eth(PortN)`-style interface aliases (osism/python-osism#2239)

### Dependencies
- @tanstack/react-query 5.100.1 → 5.100.6 (osism/python-osism#2235)
- boto3 1.42.95 → 1.43.1 (osism/python-osism#2236)
- postcss 8.5.8 → 8.5.13 (osism/python-osism#2186)
- pymysql 1.1.2 → 1.1.3 (osism/python-osism#2243)

## [v0.20260429.0] - 2026-04-29

### Added
- Allow 10G breakouts in SONiC port configuration (osism/python-osism#2174)
- Add SNMP secret handling from custom_fields to properly decode vault-encrypted values (osism/python-osism#2168)
- Add safeguard to check Ansible facts freshness before running apply (osism/python-osism#2165)
- Add SW-RAID support for baremetal node deployment and cleaning (osism/python-osism#2183)
- Introduce pytest-based unit test foundation with Zuul CI integration (osism/python-osism#2193)
- Add unit tests for osism/utils/inventory (osism/python-osism#2200)
- Add unit tests for osism/data/enums (osism/python-osism#2201)
- Add unit tests for osism/data/playbooks (osism/python-osism#2207)
- Add unit tests for osism/settings covering environment variable and secret handling (osism/python-osism#2208)
- Add unit tests for the SONiC conductor bgp and constants modules (osism/python-osism#2209)
- Add unit tests for conductor utils, SONiC interface cache, and SONiC device helpers (osism/python-osism#2210, osism/python-osism#2212, osism/python-osism#2214)
- Add unit tests for the SONiC connections module covering device/interface traversal helpers and VIP address cache handling (osism/python-osism#2215)
- Add `sonic validate` command for YANG-based config_db.json validation against bundled SONiC YANG models (osism/python-osism#2191)
- Add unit tests for conductor config and netbox helper functions (osism/python-osism#2218)
- Add unit tests for conductor SONiC interface conversion helpers (osism/python-osism#2233)
- Add unit tests for SONiC breakout port and port channel detection logic (osism/python-osism#2234)

### Changed
- Reformat code to comply with black 26.3.1 style (osism/python-osism#2181)
- Log the HTTP status code when fetching the Octavia image checksum URL (osism/python-osism#2213)

### Fixed
- Avoid eager vault lookup for YAML secrets by only decrypting files that are actually vault-encrypted (osism/python-osism#2172)
- Fix sonic list JSON serialization error and restore device name filtering (osism/python-osism#2185)
- Fix `NETBOX_FILTER_CONDUCTOR_IRONIC` and `NETBOX_FILTER_CONDUCTOR_SONIC` defaults to use `status` instead of `state` (osism/python-osism#2240)

### Dependencies
- celery 5.6.2 → 5.6.3 (osism/python-osism#2167)
- @types/node 24.12.0 → 24.12.2 (osism/python-osism#2176)
- ansible.utils 6.0.1 → 6.0.2 (osism/python-osism#2177)
- boto3 1.42.78 → 1.42.89 (osism/python-osism#2178)
- cliff 4.13.2 → 4.13.3 (osism/python-osism#2179)
- boto3 1.42.89 → 1.42.95 (osism/python-osism#2182)
- fastapi 0.135.2 → 0.136.1 (osism/python-osism#2180)
- gitpython 3.1.46 → 3.1.47 (osism/python-osism#2184)
- sqlmodel 0.0.37 → 0.0.38 (osism/python-osism#2187)
- @tanstack/react-query 5.95.0 → 5.100.1 (osism/python-osism#2160)
- cmd2 3.5.0 → 3.5.1 (osism/python-osism#2211)
- cryptography 46.0.7 → 47.0.0 (osism/python-osism#2211)
- packaging 26.1 → 26.2 (osism/python-osism#2211)
- tzdata 2026.1 → 2026.2 (osism/python-osism#2211)
- tabulate 0.10.0 → 0.9.0 (osism/python-osism#2191)
- next 16.2.1 → 16.2.4 (osism/python-osism#2190)
- tailwindcss 4.2.2 → 4.2.4 (osism/python-osism#2189)

## [v0.20260414.0] - 2026-04-14

### Added
- Add baremetal node adoption during ironic sync, with automatic adoption for nodes marked active in NetBox (osism/python-osism#2166)
- Allow burn-in of active baremetal nodes via service steps, guarded by a confirmation flag (osism/python-osism#2163)

### Dependencies
- eslint 10.0.3 → 10.1.0 (osism/python-osism#2156)
- tailwindcss 4.2.1 → 4.2.2 (osism/python-osism#2155)
- @tanstack/react-query 5.91.0 → 5.95.0 (osism/python-osism#2154, osism/python-osism#2158)
- next 16.1.6 → 16.2.1 (osism/python-osism#2146)
- @eslint/eslintrc 3.3.4 → 3.3.5 (osism/python-osism#2084)
- netbox-manager 0.20260310.0 → 0.20260322.0 (osism/python-osism#2157)
- fastapi 0.135.1 → 0.135.2 (osism/python-osism#2161)
- boto3 1.42.63 → 1.42.78 (osism/python-osism#2102)
- ara 1.7.3 → 1.7.5 (osism/python-osism#1892)

## [v0.20260320.0] - 2026-03-20

### Added
- Static default route in management VRF and syslog server configuration for SONiC device configs (osism/python-osism#2010)
- Log file command for realtime log tailing from nodes via SSH, with clush support for inventory groups and path traversal prevention (osism/python-osism#2148)

### Changed
- SONiC SNMP configuration now generates SNMP_SERVER-based config per device instead of static SNMP_COMMUNITY defaults (osism/python-osism#2010)
- Backfill changelog entries for v0.20260314.0 through v0.20260319.0 (osism/python-osism#2153)

### Fixed
- SONiC config database VERSION key renamed to VERSIONS to match device schema (osism/python-osism#2010)

### Dependencies
- deepdiff 8.6.1 → 8.6.2 (osism/python-osism#2152)
- netbox-manager 0.20260211.0 → 0.20260310.0 (osism/python-osism#2103)
- @tanstack/react-query 5.90.21 → 5.91.0 (osism/python-osism#2151)

## [v0.20260317.0] - 2026-03-17

### Added
- `--mode` and `--clean` parameters to `openstack stress` command for rolling/block execution mode and resource cleanup (osism/python-osism#2147)

### Fixed
- Cloud credential setup in stress command by integrating cloud helpers used by other OpenStack commands (osism/python-osism#2139)
- Known_hosts race condition and command injection in console subprocess calls by using list-form subprocess and `shlex.quote()` (osism/python-osism#2137)
- Host key verification failure for clush console type by adding missing SSH options (osism/python-osism#2141)
- Clush group resolver error by moving SSH options from CLI flags to clush.conf (osism/python-osism#2142)

### Dependencies
- uvicorn 0.41.0 → 0.42.0 (osism/python-osism#2138)
- redfish 3.3.4 → 3.3.5 (osism/python-osism#2123)
- hiredis 3.3.0 → 3.3.1 (osism/python-osism#2145)

## [v0.20260315.0] - 2026-03-15

### Fixed

- Move pottery import inside stdout/stderr suppression context to suppress "Monkey patched json.dumps()" message (osism/python-osism#2136)
- Fix intermittent SSH "Permission denied" errors with concurrent Ansible tasks by using per-task SSH ControlPath directories (osism/python-osism#2134)

## [v0.20260314.0] - 2026-03-14

### Added
- NetBox device link in nodes detail view for quick navigation to the device in NetBox (osism/python-osism#2124)
- Status report command (`osism report status`) with type parameter for querying host status facts via SSH (osism/python-osism#2126, osism/python-osism#2127)
- Support for fast inventory directory (`fast/`) as an alternative to `hosts.yml` for faster Ansible inventory parsing (osism/python-osism#2128)
- `--afi` filter option to `report bgp` command for filtering by address family (osism/python-osism#2133)
- Host group support to `console ssh` command, allowing inventory group names with interactive host selection (osism/python-osism#2135)

### Changed
- All hardcoded inventory paths now go through `get_inventory_path` with resolution order: minified → fast directory → hosts.yml (osism/python-osism#2128)
- Use lazy imports to reduce CLI startup time from ~11 seconds by deferring heavy library imports to first use (osism/python-osism#2130)
- Rename `report status` type from `boot` to `bootstrap` and show both True and False status by default (osism/python-osism#2131)

### Fixed
- `ReleaseUnlockedLock` error in reconciler tasks when `/run.sh` exceeds the 60s lock auto-release time (osism/python-osism#2129)
- Suppress pottery "Monkey patched json.dumps()" message on CLI invocation by deferring import in reconciler (osism/python-osism#2132)

## [v0.20260313.0] - 2026-03-13

### Added
- LLDP neighbors report command (`osism report lldp`) with per-host neighbor discovery via SSH
- BGP sessions report command (`osism report bgp`) showing peer state, uptime, and prefix counts

### Changed
- Use minified inventory (`hosts-minified.yml`) for faster host and group resolution when full host variables are not needed
- Downgrade metalbox subnet matching log from warning to debug for routed OOB addresses where the fallback path is expected
- Mask secrets in `frr_parameters`, `netplan_parameters`, and inventory hostvar API responses in addition to `kernel_append_params`

### Fixed
- Fix masking of `ironic_osism_*` secrets in `kernel_append_params` when vault decryption is unavailable by adding regex-based fallback masking by parameter name
- Fix host resolution with minified inventory by extracting hosts from group listings when `_meta.hostvars` is empty
- Fix LLDP report for single-interface hosts where `lldpctl` returns a dict instead of a list

## [v0.20260312.0] - 2026-03-12

### Added
- Tag handling for L2VPN EVPN BGP neighbor address family, allowing enablement via `bgp-af-l2vpn-evpn` tag on local interfaces
- Report memory command (`osism report memory`) to query physical memory and product UUID for all hosts in the Ansible inventory
- Configurable operator user via `OSISM_OPERATOR_USER` environment variable, replacing hardcoded "dragon" username
- Configurable FRR dummy interface via `OSISM_FRR_DUMMY_INTERFACE` environment variable
- `validate scs` command for running SCS IaaS conformity tests against OpenStack clouds
- Support for ironic_parameters from NetBox Config Context during node sync, with Ansible Vault decryption
- `--dry-run` flag for `osism sync ironic` command to preview changes without modifying Ironic baremetal nodes, with secret masking and prettified JSON output
- `osism vault check` command to verify the full vault password chain: keyfile existence, Fernet key validity, Redis storage, password decryption, and optional secrets.yml test
- FRR parameter appending to kernel_append_params for supported IPA types during ironic node sync
- Baremetal node detail page with ports listing and new API endpoint `GET /v1/baremetal/nodes/{node_uuid}/ports`
- Device role from NetBox to baremetal nodes list and detail views
- Redfish address from driver_info to baremetal node detail page
- High-value Ironic fields (conductor, fault, maintenance_reason, description, owner, lessee, traits, allocation_uuid, provision_updated_at) to baremetal node views
- IPv6 support (`osism-ipa-ipv6`) for yrzn001 IPA type kernel parameters
- `osism-ipa-metalbox` kernel parameter for yrzn001 IPA type with subnet-based metalbox lookup
- Fallback metalbox lookup via NETBOX_FILTER_CONDUCTOR_IRONIC filters when subnet matching fails
- `--skip-kernel-param` option for `osism sync ironic` to exclude specific kernel append parameters by name
- `--extra-kernel-param` option for `osism sync ironic` to add extra kernel append parameters as key=value pairs
- Kernel append params, netplan parameters, and FRR parameters display in frontend node detail view with secret masking
- Boot device set to cdrom before deploy, clean, and burn-in operations to ensure virtual media boot
- Persistence of kernel_append_params in driver_info for automated cleaning after undeploy
- Restoration of instance_info from extra before clean and burn-in commands
- Ansible Vault decryption support for frr_parameters custom field
- Power off nodes during Ironic sync to ensure a defined power state for all newly synced nodes
- Primary IPv4/IPv6 addresses in node detail view, lazy-loaded from NetBox
- Node detail view lookup by name in addition to UUID, with selection list for duplicate names
- Node properties display in the Parameters section of the detail view
- Copy-to-clipboard buttons on node detail view fields
- Metalbox `hosts_additional_entries` to the deploy playbook for baremetal deployments
- New API endpoints for lazy-loading NetBox data (`GET /v1/baremetal/nodes/{node_name}/netbox`, `POST /v1/baremetal/nodes/netbox`)
- `--netbox` CLI flag for `baremetal list` command to optionally include NetBox device roles

### Changed
- Automatic node cleaning is now enabled per node after reaching available state during ironic sync
- Generic recursive Jinja2 rendering for ironic_osism_* secrets in node attributes, replacing hard-coded per-field rendering of remote_board_* fields
- Derive AS number from hostname for yrzn001 IPA type instead of reading from frr_parameters
- Extend secret masking to keys starting with ironic_osism_* and support string-level masking of embedded secret values
- Sync flavors.yaml with osism/openstack-flavor-manager, adding SCS-4V-16-100s flavor and fixing hw_rng:allowed casing
- Renamed IPA kernel parameters from `osism_as`/`osism_ipv4` to `osism-ipa-as`/`osism-ipa-ipv4` scheme
- Prioritize `frr_local_as` from config context over hostname-derived AS number for yrzn001
- Restrict cdrom boot device override to Supermicro nodes only during deploy, burn-in, and clean operations
- Lazy-load NetBox data (device role, primary IPs) to eliminate N+1 HTTP requests on baremetal node listing
- Simplify dashboard to show only Total Nodes and Active Nodes tiles with centered layout

### Fixed
- Listing of SONiC devices by moving device retrieval to a conductor task where `NETBOX_FILTER_CONDUCTOR_SONIC` is available
- Typo in netbox command output messages ("comming" → "coming")
- Missing f-string prefix for operator_user interpolation in check mount command
- Wrong key name `kernel_append_parameters` instead of `kernel_append_params` in FRR parameter appending
- Strip whitespace from decrypted secrets used as template variables in kernel_append_params
- YAML line wrapping breaking long strings (e.g. SSH keys) in deployment playbooks by setting `width=float("inf")`
- Trailing whitespace in decrypted Vault values in frr_parameters
- Remove `frr_parameters` and `netplan_parameters` from `local_context_data` defaults to prevent duplicate encrypted values in generated playbooks
- Use correct task (`baremetal_node_set_power_state`) when switching off Ironic nodes during sync
- Copy-to-clipboard fallback for non-HTTPS connections using `document.execCommand`

### Dependencies
- @eslint/eslintrc 3.3.3 → 3.3.4
- @tailwindcss/postcss 4.2.0 → 4.2.1
- @tanstack/react-query 5.90.20 → 5.90.21
- @types/node 24.10.9 → 24.12.0
- @types/react 19.2.10 → 19.2.14
- autoprefixer 10.4.23 → 10.4.27
- axios 1.13.4 → 1.13.6
- boto3 1.38.0 → 1.42.63
- cliff 4.13.1 → 4.13.2
- community.docker 5.0.5 → 5.0.6
- eslint 9 → 10.0.3
- fastapi 0.128.0 → 0.135.1
- keystoneauth1 5.13.0 → 5.13.1
- lucide-react 0.563.0 → 0.577.0
- netbox-manager 0.20260129.0 → 0.20260211.0
- openstack-flavor-manager 0.20260127.0 → 0.20260227.0
- openstack-image-manager 0.20260128.0 → 0.20260227.0
- openstacksdk 4.9.0 → 4.10.0
- postcss 8.5.6 → 8.5.8
- setuptools 80.10.2 → 82.0.1
- sqlmodel 0.0.31 → 0.0.37
- sushy 5.9.0 → 5.10.0
- tabulate 0.9.0 → 0.10.0
- tailwind-merge 3.4.0 → 3.5.0
- tailwindcss 4.1.18 → 4.2.1
- uv 0.9.27 → 0.10.8
- uvicorn 0.40.0 → 0.41.0

## [v0.20260129.0] - 2026-01-29

### Added
- `list-exchanges` and `delete-exchanges` commands for the `rabbitmq3to4` migration tool to manage RabbitMQ exchanges during migration

### Changed
- Improved live streaming of Ansible playbook output by disabling output buffering (`PYTHONUNBUFFERED=1` and `stdbuf -oL`)

### Dependencies
- pynetbox 7.6.0 → 7.6.1

## [v0.20260128.1] - 2026-01-28

### Added
- `--cloud` parameter to all compute and baremetal manage commands (default: `admin`)

### Changed
- Migrate compute and baremetal commands to use dynamic credential handling via `setup_cloud_environment()` instead of `get_cloud_connection()`
- OpenStack CLI commands now load passwords dynamically from secrets.yml using the `os_password_<cloud>` pattern instead of relying solely on secure.yml
- Credential loading falls back to /etc/openstack/secure.yml for backward compatibility when no password is found in secrets.yml
- OpenStack connection creation uses new `get_openstack_connection` helper with proper authentication error handling
- Empty secure.yml is created in /tmp when using secrets.yml to prevent SDK from reading stale credentials
- Credential loading log messages reduced from INFO to DEBUG level

### Removed
- Unused `get_cloud_connection` and `get_cloud_project` helper functions

## [v0.20260128.0] - 2026-01-28

### Added
- Vault decrypt command for decrypting Ansible Vault encrypted files in-place
- `osism check mount` command to detect bind mount staleness by comparing container view with a fresh mount
- `osism check inode` command for quick inode display of specific files in `/opt/configuration`
- `--soft` option to `osism baremetal power off` for graceful ACPI power-off
- Inventory API endpoints to query Ansible inventory data (`/v1/inventory/hosts`, `/v1/inventory/hosts/{host}/hostvars`, `/v1/inventory/hosts/{host}/facts` and single-item variants)
- Inventory search API endpoint (`/v1/inventory/search`) with regex support for searching variables and facts across multiple hosts
- Frontend inventory page with host selection panel, tabbed view for hostvars and facts, search/filter functionality, and copy-to-clipboard support
- Global search panel in inventory frontend with regex-based search across all hosts
- Initial log message before Celery task creation in apply command
- BGP_GLOBALS_AF l2vpn_evpn configuration (advertise-all-vni, advertise-svi-ip, dad-enabled) for SONIC
- BGP_GLOBALS configuration for VRFs in SONIC, copying settings from default VRF
- VRF RD (Route Distinguisher) support for SONIC interface VRF assignment when VRF name doesn't match 'vrf<number>' pattern
- VRF support for BGP_NEIGHBOR and BGP_NEIGHBOR_AF with VRF name prefix in SONIC configuration
- Automatic VLAN creation for VRFs with Route Distinguisher (RD) in SONIC configuration
- VXLAN tunnel configuration (VXLAN_TUNNEL, VXLAN_EVPN_NVO, VXLAN_TUNNEL_MAP) for VRFs with VNI in SONIC
- L2VPN_EVPN address family to BGP_NEIGHBOR_AF for default VRF switch-to-switch connections in SONIC
- BGP_GLOBALS_AF entries with route-distinguisher and route-targets for VRFs with VNI in SONIC
- BGP_GLOBALS_ROUTE_ADVERTISE for L2VPN_EVPN address family in SONIC
- ROUTE_REDISTRIBUTE for connected route redistribution into BGP for VRFs with VNI in SONIC
- SONiC port config file for Accton-AS4630-54TE switch

### Changed
- Inventory file path from `/ansible/inventory/hosts.yml` to `/inventory/hosts.yml`
- Improved inventory frontend with type badges, alternating row backgrounds, and card layout
- Extended VRF detection to support flexible naming conventions (numeric RD or numeric VRF name) in SONIC
- Restricted l2vpn_evpn BGP configuration to switch-to-switch connections only in SONIC
- Removed unnecessary scope/family parameters from SONIC INTERFACE configuration

### Fixed
- Netbox dump showing wrong host when device not found by validating exact hostname match
- NetBox device query filter using correct `status` parameter instead of `state` for ironic and sonic conductors
- NetBox device query functions now properly raise exceptions instead of returning empty lists on configuration errors
- OpenStack connection error where `conn` variable was not assigned when `MissingRequiredOptions` exception was raised in `get_openstack_connection()`
- Added existence check for inventory file with proper 503 error response

### Dependencies
- @eslint/eslintrc 3.3.1 → 3.3.3
- @eslint/js 9.39.0 → 9.39.2
- @tanstack/react-query 5.85.5 → 5.90.20
- @types/node 22.18.0 → ^24.0.0
- @types/react 19.2.9 → 19.2.10
- ansible.utils 6.0.0 → 6.0.1
- autoprefixer 10.4.21 → 10.4.23
- axios 1.12.2 → 1.13.4
- celery 5.6.0 → 5.6.2
- cliff 4.12.0 → 4.13.1
- community.docker 5.0.3 → 5.0.5
- eslint 9.39.0 → 9.39.2
- eslint-config-next 15.5.0 → 16.1.6
- fastapi 0.124.0 → 0.128.0
- ghcr.io/astral-sh/uv 0.9.15 → 0.9.27
- gitpython 3.1.45 → 3.1.46
- greenlet 3.3.0 → 3.3.1
- huey 2.5.4 → 2.6.0
- jmespath 1.0.1 → 1.1.0
- keystoneauth1 5.12.0 → 5.13.0
- kombu 5.6.1 → 5.6.2
- lightningcss 1.30.1 → 1.30.2
- lucide-react 0.542.0 → 0.563.0
- netbox-manager 0.20251120.0 → 0.20260123.0
- netbox.netbox 3.21.0 → 3.22.0
- next 15.5.0 → 16.1.6
- node 22 → 24 (container base image)
- openstack-flavor-manager 0.20251128.0 → 0.20260127.0
- openstack-image-manager 0.20251201.0 → 0.20260128.0
- openstacksdk 4.8.0 → 4.9.0
- packaging 25.0 → 26.0
- pycparser 2.23 → 3.0
- pynetbox 7.5.0 → 7.6.0
- react 19.1.1 → 19.2.4
- react-dom 19.1.1 → 19.2.4
- setuptools 80.9.0 → 80.10.2
- sqlalchemy 2.0.45 → 2.0.46
- sqlmodel 0.0.27 → 0.0.31
- tailwind-merge 3.3.1 → 3.4.0
- tailwindcss 4.1.12 → 4.1.18
- typescript 5.9.2 → 5.9.3
- uvicorn 0.38.0 → 0.40.0
- wcwidth 0.2.14 → 0.3.1
- websockets 15.0.1 → 16.0

## [v0.20251208.0] - 2025-12-08

### Changed
- Add `--stuck-retry 1` to all openstack-image-manager calls to reduce temporary issues with the Hetzner Objectstore by automatically retrying stuck image downloads

### Dependencies
- fastapi 0.123.0 → 0.124.8

## [v0.20251205.0] - 2025-12-05

### Added
- `manage server clean` command for cleaning up problematic servers (stuck in BUILD status for more than 2 hours or in ERROR status)
- `manage loadbalancer list` command to list loadbalancers with PENDING_CREATE, PENDING_UPDATE, ERROR provisioning status or ERROR operating status
- `manage loadbalancer reset` command to reset loadbalancers stuck in PENDING_UPDATE or ERROR status and trigger failover
- `manage loadbalancer delete` command to delete loadbalancers stuck in PENDING_CREATE status
- `manage amphora restore` command to restore amphorae in ERROR state by triggering failover
- `manage amphora rotate` command to rotate amphorae older than 30 days by triggering loadbalancer failover
- `manage volume repair` command to repair volumes stuck in DETACHING, CREATING, ERROR_DELETING, or DELETING states
- Magnum and Manila queue patterns to RabbitMQ 3 to 4 migration command (magnum-conductor, manila-data, manila-scheduler, manila-share)
- `--cloud` parameter to `manage server list`, `manage server clean`, `manage server migrate`, and `manage volume list` commands for consistent OpenStack connection handling
- Initial CHANGELOG.md with history of notable changes

### Changed
- Manage commands now use `setup_cloud_environment()` and `cleanup_cloud_environment()` for OpenStack connections, ensuring proper cloud configuration with secure credential handling from vault
- SONiC port speed override now distinguishes between explicitly set NetBox speeds (always takes precedence) and derived speeds from port type (only used if port config has no speed)
- NetBox speed values are now properly converted from kbps to Mbps for SONiC configuration
- Migration check command now dynamically discovers all vhosts from queue data instead of hardcoding "/" and "/openstack"

### Fixed
- SONiC port speed override when explicitly set in NetBox was being ignored when port config file had a speed configured
- Queue count display in migrate check showing incorrect counts when queues existed in vhosts other than "/" and "/openstack"

### Removed
- Changelog generation script moved to osism/release repository

### Dependencies
- celery 5.5.3 → 5.6.0
- community.docker 5.0.2 → 5.0.3
- fastapi 0.122.0 → 0.123.8
- ghcr.io/astral-sh/uv 0.9.13 → 0.9.15
- kombu 5.5.4 → 5.6.1
- openstack-image-manager 0.20251128.0 → 0.20251201.0

## [v0.20251202.0] - 2025-12-02

### Added
- New `osism migrate rabbitmq3to4` command to assist with RabbitMQ 3 to 4 migration, including subcommands for listing, deleting classic queues, checking migration status, and preparing the openstack vhost with quorum queue defaults
- New `osism status database` command to check MariaDB Galera Cluster status with extended metrics including flow control, transaction statistics, cluster member info, and general MariaDB metrics
- New `osism status messaging` command to check RabbitMQ Cluster status across all nodes with optional hostname filtering
- Support for `event.sample` queue pattern in ceilometer for the migrate command

### Changed
- Moved `validate database` and `validate messaging` commands to `status database` and `status messaging` respectively
- Extended `status messaging` command to check all RabbitMQ nodes instead of only the first one
- Listener queues now use RabbitMQ's configured default queue type instead of forcing classic queues, enabling compatibility with quorum queues in RabbitMQ 4
- Renamed generic queue pattern key to "notifications" in migrate command for clarity
- Refactored RabbitMQ connection code into shared `osism/utils/rabbitmq.py` module

### Fixed
- Improved migration detection in `migrate rabbitmq3to4 check` with vhost-specific queue counting for more accurate status reporting

## [v0.20251130.1] - 2025-11-30

### Fixed
- Sync versions command now correctly uses openstack_version from SBOM instead of CLI argument default value

## [v0.20251130.0] - 2025-11-30

### Added
- New `osism sync versions [kolla]` command for synchronizing Kolla version information from SBOM container images to the configuration repository
- Support for `--release` parameter to sync Kolla versions from a specific OSISM release by fetching version data from the release repository
- Configurable URLs for the release repository (`--release-repository-url`) and SBOM image base path (`--sbom-image-base`)
- Dry-run mode (`--dry-run`) for previewing version synchronization without writing files
- Skopeo dependency added to container image for extracting SBOM data without requiring Docker

### Changed
- Improved SBOM image path detection to properly handle release versions by stripping 'v' prefix from version tags and detecting date patterns (YYYYMMDD) in version strings

## [v0.20251128.0] - 2025-11-28

### Dependencies
- fastapi 0.121.3 → 0.122.0
- ghcr.io/astral-sh/uv 0.9.11 → 0.9.13
- openstack-flavor-manager 0.20251101.0 → 0.20251128.0
- openstack-image-manager 0.20251109.0 → 0.20251128.0
- openstacksdk 4.7.1 → 4.8.0
- sushy 5.8.0 → 5.9.0

## [v0.20251126.2] - 2025-11-26

### Added
- Periodic exchange discovery to connect to new exchanges dynamically in the listener service
  - Background thread checks for new exchanges every 60 seconds
  - Consumer restarts automatically when new exchanges are found
  - Discovery stops automatically once all configured exchanges are available

### Fixed
- RabbitMQ 4 compatibility by using passive exchange declarations
  - Listener now waits for OpenStack services to create exchanges instead of creating them itself
  - Prevents PRECONDITION_FAILED errors when listener starts before other services
  - Removed legacy fallback that could create exchanges with wrong properties

## [v0.20251126.1] - 2025-11-25

### Changed
- Reverted Redis/Celery reliability improvements that were introduced to prevent task loss, restoring previous simpler configuration

## [v0.20251126.0] - 2025-11-25

### Added
- Shared session management for NetBox connections to prevent file descriptor exhaustion
- Robust exception handling for NetBox tasks with timeout resilience (handles ConnectTimeout, Timeout, ConnectionError, RequestException)
- Redis/Celery reliability improvements with configurable options:
  - Visibility timeout (12h) to prevent task redelivery while running
  - Task acknowledgement after completion with requeue on worker crash
  - Broker heartbeat for faster connection problem detection
  - Exponential backoff retry for Redis client
  - Configurable task time limits (24h hard, 23h soft)
- New environment variables: CELERY_VISIBILITY_TIMEOUT, CELERY_BROKER_HEARTBEAT, CELERY_TASK_TIME_LIMIT, CELERY_TASK_SOFT_TIME_LIMIT, CELERY_BROKER_POOL_LIMIT, CELERY_REDIS_MAX_CONNECTIONS, REDIS_SOCKET_TIMEOUT, REDIS_SOCKET_CONNECT_TIMEOUT, REDIS_HEALTH_CHECK_INTERVAL

### Changed
- NetBox sync lock error handling now returns success/failure status and reports failed devices at sync completion
- Worker prefetch multiplier set to 1 to prevent task hoarding

### Fixed
- File descriptor exhaustion in NetBox connections by implementing NetBoxSessionManager with connection pooling
- TypeError in sync_ironic caused by missing request_id parameter in push_task_output calls
- Format strings missing f-prefix in lock acquisition error messages
- task_track_started configuration from tuple (True,) to boolean True

### Dependencies
- cliff 4.11.0 → 4.12.0
- fastapi 0.121.1 → 0.121.3
- netbox-manager 0.20251029.0 → 0.20251120.0
- sushy 5.7.1 → 5.8.0

## [v0.20251123.0] - 2025-11-23

### Added
- `--check` parameter for `sync netbox` command to test connectivity to all configured NetBox instances
- `--list` parameter for `sync netbox` command to display all configured NetBox instances
- API connectivity checks for `sync netbox` and `sync ironic` commands with early exit on failure
- Two-stage connectivity check for NetBox (reachability then authentication)
- Progress logging during NetBox connectivity checks
- Optional `NETBOX_NAME` and `NETBOX_SITE` metadata fields for secondary NetBox instances
- Redis-based semaphore for limiting concurrent NetBox connections (configurable via `NETBOX_MAX_CONNECTIONS`)
- Timeout support for NetBox API connections

### Changed
- Renamed `--netbox-filter` parameter to `--filter` with support for filtering by name, site, or URL
- Renamed `--force-update` parameter to `--force` for `sync ironic` command
- NetBox filter now applies to both primary and secondary instances before connectivity checks
- Improved error handling for NetBox state changes with unified locking and increased timeouts
- Convert Ironic power state `None` to `n/a` for clearer user feedback

### Fixed
- Race conditions in NetBox state changes with unified lock keys per device
- Missing imports and `TimeoutHTTPAdapter` class definition for NetBox connections

### Dependencies
- community.docker 4.8.2 → 5.0.2

## [v0.20251122.0] - 2025-11-22

### Added
- New `sync netbox` command to synchronize Ironic node states to NetBox with optional URL filtering via `--netbox-filter` parameter
- `ensure_known_hosts_file()` utility function in `osism/utils/ssh.py` to automatically create `/share/known_hosts` file if missing

### Changed
- Split `sync ironic` command into two separate commands: `sync ironic` (NetBox → Ironic) and `sync netbox` (Ironic → NetBox)
- Renamed `netbox show` command to `netbox dump`
- Limit Ansible Vault decryption to Custom Fields only in sync ironic instead of all node attributes

### Fixed
- Missing `/share/known_hosts` initialization in SSH commands causing failures in new installations
- Strip whitespace from NETBOX_TOKEN to prevent authentication issues

### Removed
- `--flush-cache` parameter from inventory reconciler sync command

### Dependencies
- ghcr.io/astral-sh/uv 0.9.7 → 0.9.11

## [v0.20251120.0] - 2025-11-19

### Added
- New `baremetal clean` command to erase storage devices on baremetal nodes
- New `baremetal provide` command to move nodes from manageable to available state
- `--all` parameter for `baremetal clean` command with `--yes-i-really-really-mean-it` safety confirmation
- `--all` parameter for `baremetal provide` command to process all manageable nodes
- Device Role column to `baremetal list` command output, fetched from NetBox

## [v0.20251115.0] - 2025-11-15

### Added
- `--ironic` parameter to `baremetal dump` command to show actual deployment state from Ironic instead of NetBox, enabling comparison between planned and deployed configurations

### Changed
- Updated gardenlinux from 1877.6 to 1877.7
- Moved redfish dependency from Containerfile to project requirements

### Dependencies
- openstack-image-manager v0.20251020.0 → v0.20251109.0
- redfish 3.3.3 → 3.3.4 (now in project requirements)
- cachetools 6.2.1 → 6.2.2
- certifi 2025.10.5 → 2025.11.12
- prettytable 3.16.0 → 3.17.0
- pynacl 1.6.0 → 1.6.1
- pytest 9.0.0 → 9.0.1

## [v0.20251110.0] - 2025-11-10

### Added
- New `osism netbox show` command for displaying device information from NetBox with support for custom field parameters and field filtering
- Device Role column to `sonic list` command output for better visibility into switch roles
- VRF support to SONiC configuration generator including VRF table extraction and interface/port channel assignments
- `sonic dump` command to output NetBox config context as JSON for a specified SONiC switch
- `baremetal dump` command to output deployment playbook for a given baremetal node
- BGP configuration for VLAN interfaces with FHRP (First Hop Redundancy Protocol) support
- Detection of untagged VLAN members to route BGP peering over VLAN interfaces instead of physical interfaces

### Changed
- Refactored Collections definitions in `osism/data/enums.py` to use Role class instead of nested lists for improved readability and maintainability
- Provision state in `sonic list` now reads from NetBox custom field instead of deriving from device status
- Updated supported Garden Linux version from 1877.2 to 1877.6
- Physical interfaces that are untagged VLAN members are now excluded from BGP_NEIGHBOR and BGP_NEIGHBOR_AF configurations

### Fixed
- SONiC 400G to 4x100G breakout detection for SONiC format interfaces (Ethernet0, Ethernet2, Ethernet4, Ethernet6)

### Dependencies
- jc 1.25.5 → 1.25.6

## [v0.20251104.0] - 2025-11-04

### Added
- Cloudpod flavors to the manage flavors command
- Automatic `kolla_action_stop_ignore_missing=true` for kolla-ansible stop actions

### Dependencies
- community.docker 4.8.1 → 4.8.2
- fastapi 0.119.1 → 0.120.4
- huey 2.5.3 → 2.5.4
- netbox-manager 0.20250915.0 → 0.20251029.0
- openstack-flavor-manager 0.20251021.0 → 0.20251101.0
- uv 0.9.4 → 0.9.7

## [v0.20251101.0] - 2025-11-01

### Dependencies
- eslint 9.34.0 → 9.39.0

## [v0.20251029.0] - 2025-10-29

### Added
- Support for custom CONFIG DB VERSION override via `config_version` in `sonic_parameters` custom field

### Changed
- Port speed is now used as fallback for `valid_speeds` when not configured in port config
- Optimized SONIC configuration generation performance by eliminating N+1 query problems and implementing bulk fetching strategies
- Further optimized SONIC configuration generation with global caches for metalbox devices and VIP addresses

### Fixed
- Validation of 6th column in port config to prevent non-numeric values (like autoneg on/off) from being incorrectly parsed as valid_speeds

## [v0.20251026.0] - 2025-10-26

### Fixed
- AS4625-54T port detection now correctly extracts port numbers from alias format `Eth1(Port1)` using the existing `_extract_port_number_from_alias()` helper function instead of an inline regex that failed on non-standard alias formats

## [v0.20251022.0] - 2025-10-22

### Added
- Configurable Celery worker concurrency via `OSISM_CELERY_CONCURRENCY` environment variable with intelligent default based on CPU count (min of cpu_count, 4)
- Support for 400G to 4x100G breakout ports with 8 lanes in SONiC configuration
- Support for unencrypted secrets.yml files as development mode fallback

## [v0.20251021.0] - 2025-10-21

### Added
- `sync ceph-keys` command for synchronizing Ceph keys
- `--create-application-credential` / `--nocreate-application-credential` parameter to project create command
- Cloudpod flavor definitions

### Changed
- Use new object storage URL (`nbg1.your-objectstorage.com/osism`) for Cluster API, Gardener, Gardenlinux, and Octavia image management
- Use `registry.osism.cloud` cache for container base image
- Sync ironic maintenance state unconditionally with all netboxes during ironic sync to prevent inconsistencies

### Dependencies
- ansible-runner 2.4.1 → 2.4.2
- fastapi 0.118.0 → 0.119.1
- ghcr.io/astral-sh/uv 0.8.23 → 0.9.4
- hiredis 3.2.1 → 3.3.0
- openstack-flavor-manager 0.20250918.0 → 0.20251021.0
- openstack-image-manager 0.20250912.0 → 0.20251020.0
- sqlmodel 0.0.25 → 0.0.27
- uvicorn 0.37.0 → 0.38.0

## [v0.20251012.0] - 2025-10-12

### Added
- Cloudpod collections (cloudpod-infrastructure, cloudpod-openstack, cloudpod-ceph) for deployment orchestration
- `--show-tree` parameter to the apply command to display execution tree for collections without additional output
- Command to manage special ClusterAPI Gardener images (`manage image clusterapi gardener`)
- `--user` and `--user-domain` parameters to server list command to filter servers by user
- Additional ID columns (User ID, Domain, Project ID) to server list command output based on filter flags
- OpenStack stress testing command (`openstack stress`)
- Project management commands (`manage project create` and `manage project sync`)

### Changed
- Octavia deployment now waits for Nova deployment to complete
- Updated supported ClusterAPI Kubernetes images from 1.31, 1.32, 1.33 to 1.32, 1.33, 1.34

### Fixed
- Removed duplicate designate entry from cloudpod-openstack collection

### Dependencies
- ansible-core 2.19.2 → 2.19.3
- community.docker 4.8.0 → 4.8.1
- ghcr.io/astral-sh/uv 0.8.22 → 0.8.23

## [v0.20251004.0] - 2025-10-04

### Added
- Arguments field to ansible execution tracking for capturing ansible-playbook command-line arguments in execution log records
- Host extraction from Ansible output using regex pattern matching for complete audit trail

### Changed
- Ansible execution logging now includes command-line arguments passed to ansible-playbook
- Host list in execution records is now populated from actual Ansible output instead of empty placeholder

### Dependencies
- community.docker 4.7.0 → 4.8.0

## [v0.20251003.0] - 2025-10-03

### Changed
- Track all Ansible play executions in `/share/ansible-execution-history.json` with timestamp, runtime version, hosts, and result status

### Dependencies
- axios 1.11.0 → 1.12.2
- fastapi 0.116.2 → 0.118.0
- ghcr.io/astral-sh/uv 0.8.18 → 0.8.22
- paramiko 3.5.1 → 4.0.0
- pyyaml 6.0.2 → 6.0.3
- uvicorn 0.35.0 → 0.37.0

## [v0.20250919.0] - 2025-09-19

### Changed
- Add os_purpose to image template metadata

### Dependencies
- fastapi 0.116.1 → 0.116.2
- ghcr.io/astral-sh/uv 0.8.17 → 0.8.18
- netbox-manager 0.20250825.0 → 0.20250915.0
- openstack-flavor-manager 0.20250912.0 → 0.20250918.0
- sqlmodel 0.0.24 → 0.0.25

## [v0.20250914.0] - 2025-09-14

### Added
- Accton-AS9726-32D to list of supported SONiC HWSKUs

### Changed
- Ubuntu CAPI image management now supports current, past and future Ubuntu LTS versions (regex pattern updated to match all even-numbered Ubuntu versions)

### Dependencies
- actions/setup-python v5 → v6
- ansible-core 2.19.1 → 2.19.2
- deepdiff 8.6.0 → 8.6.1
- ghcr.io/astral-sh/uv 0.8.13 → 0.8.17
- openstack-flavor-manager 0.20250827.0 → 0.20250912.0
- openstack-image-manager 0.20250827.0 → 0.20250912.0
- openstacksdk 4.7.0 → 4.7.1
- redfish 3.3.1 → 3.3.3

## [v0.20250902.0] - 2025-09-02

### Added
- Pagination to nodes page with 10 items per page, Previous/Next navigation, smart page number display with ellipsis, and auto-reset to page 1 when filters change

### Fixed
- Missing `check_task_lock_and_exit` function in conductor utils that caused AttributeError in `osism.tasks.conductor.sync_ironic` task

### Dependencies
- lucide-react 0.541.0 → 0.542.0

## [v0.20250827.0] - 2025-08-27

### Added
- Cloud profile password support to image manager with automatic loading from encrypted secrets.yml
- Garden Linux image management command (`osism manage image gardenlinux`)
- Local flavor definitions file with SCS mandatory flavors
- Task lock/unlock functionality to prevent new task execution with `osism lock`, `osism unlock`, and `osism lock status` commands
- Redis-based task locking mechanism with metadata storage (user, timestamp, reason)
- Lock checks at all main Celery task entry points and worker startup
- Command-level lock checks for immediate user feedback when tasks are locked

### Changed
- Cloud authentication now uses file-based approach with temporary secure.yml instead of environment variables
- Extracted cloud configuration logic into reusable helper functions for OpenStack tasks
- Applied cloud authentication to flavor_manager task
- Default flavor definitions changed from 'scs' to 'local'
- Default lock user changed from current system user to "dragon"
- Added *.swp to .gitignore

### Fixed
- Password values are now properly converted to strings in cloud authentication
- Garden Linux image build date handling uses actual dates instead of null placeholder
- Removed leftover ignore_env parameter from ImageOctavia command

### Dependencies
- openstack-image-manager 0.20250508.0 → 0.20250827.0
- openstack-flavor-manager 0.20250413.0 → 0.20250827.0
- prompt-toolkit 3.0.51 → 3.0.52
- @types/react 19.1.11 → 19.1.12
- @types/react-dom 19.1.7 → 19.1.8

## [v0.20250826.0] - 2025-08-26

### Changed
- Migrate Renovate config from `fileMatch` to `managerFilePatterns`

### Fixed
- Alignment in the baremetal nodes table in the frontend

### Dependencies
- ansible-core 2.19.0 → 2.19.1
- ara 1.7.2 → 1.7.3
- netbox-manager 0.20250823.0 → 0.20250825.0
- @types/node 22.17.2 → 22.18.0

I'll now create the merged changelog entry based on the batch provided:

## [v0.20250824.1] - 2025-08-24

### Added
- Name-based sorting with reversible direction (A-Z/Z-A) for the nodes list in frontend
- Created_at and updated_at timestamp display in baremetal nodes list

### Changed
- Improved baremetal nodes layout using CSS Grid for consistent column alignment
- Moved Power and Provision status badges to header row (right-aligned)
- Removed resource class field from node information display

### Fixed
- Baremetal node IDs now correctly use attribute access for OpenStack SDK Resource objects instead of dict access

## [v0.20250824.0] - 2025-08-24

### Added
- Real-time Events tab with Redis-based event streaming for Baremetal events
- WebSocket endpoint `/v1/events/openstack` for real-time streaming of all OpenStack events
- WebSocket connection manager with support for event filtering by service type, event type, and resource name
- WebSocket connection with custom useWebSocket hook for event streaming
- RabbitMQ listener support for multiple OpenStack services (Nova, Neutron, Cinder, Glance, Keystone, Ironic)
- Real-time event broadcasting from RabbitMQ notifications to WebSocket clients
- Redis-based event bridge for cross-container communication
- Event filtering by event types and node names
- UI components for events: EventsList, EventsFilters, ConnectionStatus
- Event pause/resume, auto-reconnection, and live event counters
- TypeScript types for OpenStack and Baremetal events
- WebSocket CORS headers and Redis pub/sub integration
- Maintenance state filter (All/Active/Maintenance) to baremetal nodes page
- Health check endpoint at `/api/health` for frontend service
- Runtime configuration endpoint at `/api/config` for dynamic environment variable reading

### Changed
- Default API URL for frontend changed from `http://localhost:8000` to `http://api:8000`
- Frontend API URL environment variable renamed from `NEXT_PUBLIC_API_URL` to `NEXT_PUBLIC_OSISM_API_URL`
- Frontend now supports runtime API URL configuration via `/api/config` endpoint
- Node.js base image updated from v18 to v22 in frontend Containerfile
- PostCSS configuration updated to use `@tailwindcss/postcss` plugin (preparation for Tailwind CSS 4)

### Fixed
- Made `uuid` and `maintenance` fields optional in BaremetalNode model to handle incomplete data
- Improved null safety in node search filtering logic to prevent client-side errors

### Removed
- Recent Nodes section from frontend landing page

### Dependencies
- @tailwindcss/postcss 4.1.12 (new)
- @tanstack/react-query 5.84.2 → 5.85.5
- @types/node 20.19.10 → 22.17.2
- @types/react 19.1.9 → 19.1.11
- date-fns 4.1.0 (new)
- eslint 9.33.0 → 9.34.0
- eslint-config-next 15.4.6 → 15.5.0
- lucide-react 0.539.0 → 0.541.0
- next 15.4.6 → 15.5.0
- tailwindcss 3.4.17 → 4.0.0
- websockets 15.0.1 (new)

## [v0.20250823.0] - 2025-08-23

### Added
- IPv4 address support for SONiC switch port configuration with automatic address assignment from NetBox
- `manage baremetal burnin` command to trigger burn-in of baremetal nodes with CPU, memory, and disk stress tests
- `baremetal burnin` alias command for convenience
- `manage baremetal maintenance set` and `manage baremetal maintenance unset` commands
- Support for "clean failed" state in Ironic sync to recover nodes from failed burn-in
- 4x10G breakout mode for SONiC interface configuration
- `/v1/baremetal/nodes` API endpoint returning all Ironic-managed baremetal nodes
- Transfer role IPv4 interfaces included in BGP neighbor configuration with dual-stack support
- Next.js frontend application with dashboard, nodes, and services pages, including API integration and Docker configuration

### Changed
- SONiC IPv4 interface configuration now uses proper scope and family parameters instead of admin_status
- Output of `openstack.baremetal_node_list` task returns full node objects instead of formatted dict
- BGP detection excludes interfaces with direct IPv4 addresses (non-transfer role)
- BGP neighbor configuration sets v6only=false for transfer role IPv4 interfaces
- Skip ipv6_unicast BGP configuration for transfer role IPv4 interfaces
- Reverted support for multiple IPv4 addresses per interface in NetBox integration, returning to single IPv4 address behavior

### Fixed
- Generated SONiC configuration now includes VERSION database entry and base interface entries
- NETBOX_TOKEN is now always converted to string type to prevent type errors
- Port speed detection for 4x25G breakout mode (was incorrectly checking for 50000 instead of 25000)

### Dependencies
- cliff 4.10.0 → 4.11.0
- community.docker 4.6.2 → 4.7.0
- keystoneauth1 5.11.1 → 5.12.0
- netbox-manager 0.20250803.0 → 0.20250823.0
- react 19.1.0 → 19.1.1
- react-dom 19.1.0 → 19.1.1
- sushy 5.7.0 → 5.7.1
- uv 0.8.4 → 0.8.13

## [v0.20250804.0] - 2025-08-04

### Added
- `osism baremetal deploy` command for deploying baremetal infrastructure
- `osism baremetal list` command for listing baremetal nodes
- `osism baremetal ping` command for connectivity testing
- `osism baremetal undeploy` command for removing baremetal deployments
- `osism sonic list` command to display SONiC switches with name, OOB IP, primary IP, HWSKU, version, and provision state

### Changed
- Centralize SSH known_hosts file management to `/share/known_hosts` across compose, console, container, log, and sonic commands
- Filter out underscore-prefixed keys in SONiC device configuration context
- Use psql table format for `sonic list` command output

### Fixed
- Remove duplicate SSH known_hosts cleanup log messages
- ssh-keygen availability check that failed with exit code 1 due to `ssh-keygen --help` returning non-zero

### Dependencies
- netbox-manager 0.20250622.1 → 0.20250803.0

## [v0.20250709.0] - 2025-07-09

### Added
- SONiC ZTP (Zero Touch Provisioning) command for status check, enable, and disable operations
- SONiC reboot command for remotely rebooting switches
- SONiC factory reset command using ONIE uninstall mode with safety confirmation
- SONiC show command for executing arbitrary show commands on switches
- SONiC console command for interactive SSH access to switches
- SONiC backup command for configuration backup without modifications
- SONiC load command to load configuration without service restart
- SONiC reload command to load configuration with service restart
- Unified Metalbox IP lookup for DNS and NTP server configuration in SONiC
- DNS_NAMESERVER configuration support for SONiC switches
- Automatic provision_state update to 'ztp' in NetBox after SONiC factory reset

### Changed
- Refactor sonic command to dedicated module (`osism.commands.sonic`)
- Refactor sonic commands into separate `load` and `reload` subcommands for better clarity
- Renamed `manage sonic` commands to `sonic` (e.g., `osism manage sonic backup` → `osism sonic backup`)
- Renamed API endpoint `/v1/switches` to `/v1/sonic`
- ZTP command now uses positional action argument (`status`, `enable`, `disable`) instead of `--enable`/`--disable` flags
- ZTP status check now uses `show ztp status` instead of `sudo config ztp status`
- Show command parameter is now optional to display available commands when omitted
- Centralize Redlock creation with output suppression via new `utils.create_redlock()` method
- Improve pottery logger output suppression in `create_redlock` by setting logger level to CRITICAL
- Suppressed paramiko logging messages in sonic commands

### Dependencies
- cryptography 45.0.4 → 45.0.5
- fastapi 0.115.14 → 0.116.0
- ghcr.io/astral-sh/uv 0.7.17 → 0.7.19
- transitions 0.9.2 → 0.9.3

## [v0.20250701.0] - 2025-07-01

### Added
- Redfish management command `osism manage redfish list` supporting EthernetInterfaces, NetworkAdapters, and NetworkDeviceFunctions resource types
- Configurable Redfish connection timeout via `REDFISH_TIMEOUT` environment variable
- Script `redfishMockupCreate.py` for creating Redfish mockups from live systems
- `--format` parameter to `osism manage redfish list` command supporting table (default) and JSON output formats
- `--column` parameter to `osism manage redfish list` command for dynamic column selection in both table and JSON output
- Integrated NetBox local_context_data as default variables in baremetal playbook generation
- Added osism.commons.operator role to baremetal bootstrap playbook

### Changed
- Refactored `sync_ironic` by extracting node attributes preparation into separate `_prepare_node_attributes` method
- Improved error handling in conductor configuration when resolving image and network IDs
- Simplified Redfish EthernetInterfaces output by removing unused fields (full_duplex, auto_neg, vlan, vlans, state)
- Removed status column from redfish list output for network adapters and device functions
- Refactored redfish column filtering with centralized column mapping management
- Skip UUID resolution for image URLs in conductor configuration, allowing external HTTP image sources for Ironic deployments

### Fixed
- Improved error handling in `_get_network_device_functions` for NetworkAdapter processing
- Removed redundant instance_info restore during baremetal undeploy

### Dependencies
- ghcr.io/astral-sh/uv 0.7.16 → 0.7.17
- redfish 3.3.1 (new)
- validators 0.35.0 (new)

## [v0.20250628.0] - 2025-06-28

### Changed
- Refactored API endpoints with proper error handling, HTTP exception handling, Pydantic Field descriptions, and OpenAPI documentation
- Extracted device search logic into reusable `find_device_by_identifier` function in API
- Added structured logging configuration with proper logger hierarchy for API server
- Configured CORS middleware with specific allowed methods and headers
- Moved `playbooks.py` and `enums.py` from `osism.core` to `osism.data` package

### Fixed
- Fixed TypeError in `switches_ztp_complete` by converting RecordSet to list before indexing

### Removed
- Removed unused `osism/actions` module
- Removed unused `osism/plugins` module
- Removed `osism/core` package (moved contents to `osism/data`)

### Dependencies
- uvicorn 0.34.3 → 0.35.0
- ghcr.io/astral-sh/uv 0.7.15 → 0.7.16

## [v0.20250627.0] - 2025-06-27

### Added
- New `manage sonic` command for SONiC switch configuration management via SSH
- Support for Eth(Port) alias format in SONiC port alias mapping (e.g., Eth1(Port1) → Ethernet0)
- Accton-AS4625-54T to supported SONiC HWSKUs list
- POST `/v1/switches/{identifier}/ztp/complete` endpoint for SONiC ZTP completion with provision state update
- Global NTP parameters configuration for SONiC switches
- Device-specific NTP server assignment for SONiC switches based on OOB network connection
- Breakout owner and port metadata fields to SONiC breakout port configurations
- `--flush-cache` parameter to `osism sync inventory` command to force cache flush during synchronization

### Changed
- API endpoints now include `/v1` prefix (e.g., `/meters/sink` → `/v1/meters/sink`)
- SONiC interface to alias conversion now uses port config for accurate alias generation
- Replace HWSKU with serial number as identifier in `/v1/switches/{identifier}/ztp/complete` endpoint for simpler device lookup
- Remove loopback BGP neighbors from SONiC configuration generation to prevent routing issues

### Fixed
- SONiC port channel peer type detection for single device configurations now correctly identifies internal peers
- SONiC spine group detection for single device config generation now considers all spine/superspine devices
- Baremetal ports are now always created during Ironic sync, not only for PXE boot interfaces

### Removed
- netmiko dependency (no longer needed)

### Dependencies
- ghcr.io/astral-sh/uv 0.7.13 → 0.7.15
- netbox-manager 0.20250621.0 → 0.20250622.1
- paramiko 3.5.0 → 3.5.1
- fastapi 0.115.13 → 0.115.14

## [v0.20250621.0] - 2025-06-21

### Added
- Save instance_info on baremetal undeploy to preserve deployment parameters
- Maintenance mode detection to baremetal deploy command
- `manage dnsmasq` command to apply dnsmasq role in infrastructure environment
- `manage ironic` and `manage sonic` command aliases for sync operations
- Device-specific sync support to SONiC sync command (`osism sync sonic <device>`)
- `--diff/--no-diff` parameter to SONiC sync command to show configuration differences
- First-time configuration hints to SONiC sync output when no previous config exists
- Real-time device progress output to SONiC sync command
- Diff checking to SONiC configuration export functions with detailed logging
- Configuration diff saved to NetBox device journal when changes are detected
- Hostname symlinks when exporting SONiC configurations with serial number identifiers
- Configurable identifier (hostname or serial number) for SONiC ZTP export file naming via SONIC_EXPORT_IDENTIFIER setting
- Accton-AS5835-54X port configuration for SONiC
- Optional valid_speeds column support for SONiC port configuration files
- Management interfaces (mgmtTenGigE) to Accton-AS7326-56X and Accton-AS7726-32X port configs
- Management interfaces (tenGigE33/34) to Accton-AS9716-32D port config
- ZTP mode configuration (inband/out-of-band, IPv4/IPv6) to default SONiC config
- TELEMETRY gnmi section to default SONiC config
- MGMT_PORT eth0 configuration to default SONiC config
- ROUTE_REDISTRIBUTE configuration for connected routes to BGP
- Superspine device role to supported SONiC device roles
- Group-based AS calculation for interconnected spine/superspine switches using BFS algorithm
- Port channel (LAG) support to SONiC configuration generation with PORTCHANNEL, PORTCHANNEL_INTERFACE, and PORTCHANNEL_MEMBER sections
- InterfaceCache class with thread-local storage for device interfaces in SONiC configuration
- Device-specific port configuration mapping for interface name conversion
- Global caching for NTP servers and port configurations to reduce API calls
- Comprehensive breakout port detection and handling with device-specific logic
- Cache management functions for clearing caches during sync operations
- New `connections.py` module with centralized connection detection helpers for SONiC
- Port Channel device support to SONiC peer type detection

### Changed
- Refactor SONiC conductor module into modular subdirectory structure with separate files for constants, device helpers, interface conversion, BGP, config generation, exporting, and sync operations
- SONiC configuration storage from config context to device local context in NetBox
- Configuration files are now only written when content has actually changed
- Refactored SONiC connection detection to use NetBox's connected_endpoints API instead of legacy cable-based detection
- SONiC export identifier default changed from hostname to serial-number
- BGP neighbors are now configured on port channel interfaces instead of individual member interfaces
- Set BGP peer_type to internal for neighbors with matching AS numbers (enables automatic iBGP vs eBGP detection)
- Set BGP `always_compare_med` to true in base SONiC configuration
- Add `intf_naming_mode: standard` to SONiC device metadata configuration
- Add `default_config_profile` and `frr_mgmt_framework_config` to DEVICE_METADATA
- BGP max_ebgp_paths and max_ibgp_paths increased from 1 to 2 in default SONiC config
- Added ibgp_equal_cluster_length setting to BGP address families
- SONiC port channel fast_rate setting from "false" to "true" for improved LACP convergence
- Sorted and reorganized keys in `files/sonic/config_db.json`
- Moved static DEVICE_METADATA to `files/sonic/config_db.json`
- Updated Accton-AS5835-54T port config with valid_speeds column and corrected index values
- Updated Accton-AS7326-56X port config with valid_speeds column, 0-based indexing, and corrected alias naming
- Updated Accton-AS7726-32X port config with valid_speeds column
- Updated Accton-AS9716-32D port config with valid_speeds and fec columns

### Removed
- SONiC database version configuration (VERSIONS.DATABASE) from generated config
- REQUIRED_CONFIG_SECTIONS constant from SONiC conductor (sections are now handled dynamically)

### Dependencies
- deepdiff (new dependency for configuration comparison)
- fastapi 0.115.12 → 0.115.13
- netbox-manager 0.20250529.1 → 0.20250621.0

## [v0.20250616.0] - 2025-06-16

### Added
- New `sync sonic` command for SONiC configuration preparation
- SONiC port configuration files for Edgecore switches:
  - Accton-AS5835-54T (48x10G + 6x100G ports)
  - Accton-AS7326-56X (48x25G + 8x100G ports)
  - Accton-AS7726-32X (32x100G ports)
  - Accton-AS9716-32D (32x400G ports)
- `get_port_config` method for parsing SONiC HWSKU configuration files
- Task output streaming to ironic sync command with `--task-timeout` option
- SONiC device filtering based on NETBOX_FILTER_CONDUCTOR_SONIC, device roles, 'managed-by-osism' tag, and HWSKU configuration
- SONiC config.json generation with DEVICE_METADATA, PORT, LOOPBACK, and FEATURE sections
- Helper functions for device metadata extraction (platform, hostname, MAC address)
- SONiC version support with DEFAULT_SONIC_VERSION constant and VERSIONS section
- NetBox config context storage for generated SONiC configurations
- Dynamic admin_status based on interface cable connections in NetBox
- Management interface (eth0) configuration with OOB IP address
- Comprehensive VLAN configuration support including VLAN, VLAN_MEMBER, and VLAN_INTERFACE sections
- Support for tagged/untagged VLANs and VLAN interfaces (SVIs) with multiple IP addresses
- Loopback interface configuration generation from NetBox virtual interfaces with IPv4/IPv6 support
- NetBox to SONiC interface name conversion with speed-based port multipliers
- Breakout port support with automatic detection and BREAKOUT_CFG/BREAKOUT_PORTS generation
- Base configuration template support using /etc/sonic/config_db.json
- IPv6 link-local only mode configuration for connected non-management interfaces
- BGP configuration support:
  - BGP_GLOBALS with router_id from device primary IP
  - Automatic local ASN calculation from IPv4 addresses
  - BGP_GLOBALS_AF_NETWORK for Loopback0 devices
  - BGP_NEIGHBOR for connected interfaces with external peer type
  - Dual BGP neighbor configuration with interface-based and IP-based entries
  - Address family configuration for IPv4 and IPv6 unicast
- Port type to speed mapping covering RJ45, optical, CX4, and virtual types (100Mbps to 400Gbps)
- Default port parameters (adv_speeds, autoneg, link_training, unreliable_los)
- NTP_SERVER configuration from manager and metalbox devices
- SONiC configuration export to local files with configurable directory, prefix, and suffix
- Bootstrap playbook generation for baremetal node config drives

### Changed
- Refactored task output streaming into helper functions in `osism.utils` (`fetch_task_output`, `push_task_output`, `finish_task_output`)
- Standardized "NetBox" capitalization in comments and logging messages
- Refactored SONiC functionality into dedicated sonic.py module
- PORT entries in SONiC configuration are now naturally sorted
- Extracted get_device_oob_ip() to shared netbox.py module
- Renamed `NETBOX_FILTER_CONDUCTOR` to `NETBOX_FILTER_CONDUCTOR_IRONIC` for clarity
- Renamed `get_nb_device_query_list()` to `get_nb_device_query_list_ironic()` for consistency
- SONiC configuration generation now preserves existing config_db.json sections
- Management-only interfaces are now excluded from connected interface detection
- SONiC port aliases now use correct NetBox-style notation based on port speed and breakout status

### Fixed
- Use device.role instead of device.device_role for NetBox API compatibility
- DEFAULT_SONIC_ROLES names corrected to match NetBox slug format
- NetBox oob_ip usage to handle direct CIDR notation return value from pynetbox

### Dependencies
- community.docker 4.6.0 → 4.6.1
- ghcr.io/astral-sh/uv 0.7.11 → 0.7.13
- keystoneauth1 5.11.0 → 5.11.1
- kubernetes 32.0.1 → 33.1.0
- cdrkit added to container image for config drive generation

## [v0.20250605.0] - 2025-06-05

### Added
- Validate docker version command for checking Docker versions across nodes
- STDIN support for vault password set command, enabling piping passwords directly (e.g., `echo password | osism vault password set`)
- Templating support for Ironic driver passwords from NetBox secrets using `remote_board_password`
- Templating support for Ironic driver usernames from NetBox secrets using `remote_board_username`
- Resolution of `image_source` names to UUIDs in conductor config, following the same pattern as deploy_kernel and deploy_ramdisk

### Changed
- Refactored conductor.py into smaller focused modules (config.py, netbox.py, ironic.py, utils.py) for better maintainability
- **BREAKING:** Baremetal deploy/undeploy commands now use positional arguments instead of `--name` parameter (e.g., `osism baremetal deploy <node>` instead of `osism baremetal deploy --name <node>`)
- Image name to UUID conversion in conductor config now skips values that are already valid UUIDs, reducing unnecessary API calls

### Fixed
- AttributeError when NetBox device secrets field is None
- deep_decrypt now properly handles None values and list/array structures

### Dependencies
- ghcr.io/astral-sh/uv 0.7.9 → 0.7.11
- openstacksdk 4.5.0 → 4.6.0

## [v0.20250602.0] - 2025-06-02

### Changed
- Reduce the reconciler sync timeout to 300 seconds
- Allow to change task timeout via OSISM_TASK_TIMEOUT environment variable
- Suppress "Registering Redlock" log messages during Ansible task locking

### Dependencies
- celery 5.5.2 → 5.5.3
- kombu 5.5.3 → 5.5.4
- uvicorn 0.34.2 → 0.34.3
- ghcr.io/astral-sh/uv 0.7.8 → 0.7.9

## [v0.20250530.0] - 2025-05-30

### Added
- Command to list baremetal nodes (`manage baremetal list`)
- Command to deploy baremetal nodes (`manage baremetal deploy`)
- Command to undeploy baremetal nodes (`manage baremetal undeploy`)
- Metadata (netplan_parameters, frr_parameters) to baremetal node sync from NetBox
- NetBox task to get addresses by device and interface

### Changed
- NetBox manage command now uses the netbox-manager's new 'run' subcommand

### Fixed
- Typo in baremetal deploy/undeploy confirmation messages

### Dependencies
- netbox-manager 0.20250525.0 → 0.20250529.1
- setuptools 80.8.0 → 80.9.0

## [v0.20250525.0] - 2025-05-25

### Added
- Cold migration support for `osism manage compute migrate` command, automatically migrating instances in SHUTOFF state with automatic resize confirmation
- New `--no-cold-migration` parameter to skip cold migration and preserve previous behavior
- New `osism manage compute migration list` command to list and filter migrations by host, server, user, project, status, type, and date range
- New `sync netbox` command (placeholder for future implementation)

### Changed
- Renamed internal task `sync_netbox_with_ironic` to `sync_ironic` for clarity
- Renamed `NETBOX_FILTER_LIST` to `NETBOX_FILTER_CONDUCTOR` for configuration clarity
- Updated warning in `--no-wait` parameter description to note that cold migrated instance resizes will not be confirmed
- Improved migration status messages to show migration type (live/cold)
- Add Redis locks to prevent duplicate periodic task registration when multiple workers start up
- Make periodic inventory reconciler configurable (set `INVENTORY_RECONCILER_SCHEDULE = 0` to disable)
- Make periodic ansible facts gathering configurable (set `GATHER_FACTS_SCHEDULE = 0` to disable)
- Add missing type annotations to LogConfig in API module
- Cleanup ansible requirements, removing unused collections

### Removed
- pydantic from direct requirements (now pulled in as transitive dependency)

### Dependencies
- ansible-core 2.18.5 → 2.18.6
- cliff 4.9.1 → 4.10.0
- cloud.common 4.0.0 → 4.1.0
- community.general 10.6.0 → 10.7.0
- ghcr.io/astral-sh/uv 0.7.6 → 0.7.8
- hiredis 3.1.1 → 3.2.1
- keystoneauth1 5.10.0 → 5.11.0
- kubernetes.core 5.2.0 → 5.3.0
- netbox-manager 0.20250508.0 → 0.20250525.0
- pydantic 1.10.22 → 2.11.4
- pynetbox 7.4.1 → 7.5.0
- setuptools 80.4.0 → 80.8.0
- sqlalchemy 2.0.40 → 2.0.41
- sushy 5.5.0 → 5.6.0
- uv 0.7.3 → 0.7.8

## [v0.20250514.0] - 2025-05-14

### Added
- New `netbox` command as an nbcli wrapper with support for info, search, filter, and shell console types
- Added `nbcli` to requirements for NetBox CLI support

### Changed
- Renamed environment variable `OSISM_CONDUCTOR_NETBOX_FILTER_LIST` to `NETBOX_FILTER_LIST` for conductor configuration
- Renamed `netbox ping` command to `get versions netbox`
- Renamed logger name from `mycoolapp` to `osism` in API logging configuration
- Improved task logging by adding descriptive labels to task IDs for better traceability
- Added support for `NETBOX_URL` as alternative environment variable for `NETBOX_API`
- Use container image cache (`registry.osism.tech/dockerhub/python`) as base image
- Allow override of ironic parameters in NetBox using custom field `ironic_parameters` with recursive merge and vault decryption support
- Updated supported Cluster API Kubernetes images to versions 1.31, 1.32, and 1.33 (removed 1.30)
- Refactored conductor tasks to use dedicated functions (`get_configuration()` and `get_nb_device_query_list()`) instead of initializing in worker process init
- Increased Redlock auto-release time from 60 to 600 seconds and acquire timeout from 20 to 120 seconds for Ironic sync

### Fixed
- Fixed handling of NETBOX_FILTER_LIST environment variable by moving query list generation to a dedicated function
- Fixed null pointer exception when device.oob_ip is None during Ironic sync

### Removed
- Removed `netbox sync` command
- Removed `sync_inventory_with_netbox` reconciler task
- Removed `nornir` and `nornir-ansible` from requirements (never integrated)
- Removed usage of deprecated NetBox custom fields `oob_type`, `oob_address`, and `oob_port`

### Dependencies
- community.grafana 2.1.0 → 2.2.0
- deepdiff 8.4.2 → 8.5.0
- hiredis 3.1.0 → 3.1.1
- jc 1.25.4 → 1.25.5
- netbox-manager v0.20250314.0 → 0.20250508.0
- openstack-image-manager 0.20250423.0 → 0.20250508.0
- python 3.13.2 → 3.13.3
- setuptools 80.3.1 → 80.4.0
- uv 0.7.2 → 0.7.3

## [v0.20250505.0] - 2025-05-05

### Changed
- Netbox/Ironic sync no longer creates Nova flavors for baremetal nodes since Nova is not used for baremetal provisioning

### Dependencies
- celery 5.5.1 → 5.5.2
- community.crypto 2.26.0 → 2.26.1
- community.docker 4.5.2 → 4.6.0
- ghcr.io/astral-sh/uv 0.6.16 → 0.7.2
- setuptools 79.0.1 → 80.3.1

## [v0.20250425.0] - 2025-04-25

### Added
- Configuration parameter for a list of NetBox filters to define subsets of devices for Ironic synchronization
- Option to list all volumes of a specific project or domain
- Option to list all servers of a specific project or domain
- Support for updating multiple NetBox instances via `NETBOX_SECONDARIES` environment variable

### Changed
- Always use a cloud profile when managing the Octavia image
- NetBox API initialization is no longer performed on startup events, using a centralized connection helper instead

### Dependencies
- ansible-core 2.18.4 → 2.18.5
- ansible.netcommon 7.2.0 → 8.0.0
- ansible.utils 5.1.2 → 6.0.0
- celery 5.5.0 → 5.5.1
- community.general 10.5.0 → 10.6.0
- ghcr.io/astral-sh/uv 0.6.12 → 0.6.16
- kombu 5.5.2 → 5.5.3
- openstack-flavor-manager 0.20250314.0 → 0.20250413.0
- openstack-image-manager 0.20250407.0 → 0.20250423.0
- openstacksdk 4.4.0 → 4.5.0
- prompt-toolkit 3.0.50 → 3.0.51
- pydantic 1.10.21 → 1.10.22
- setuptools 78.1.0 → 79.0.1
- uvicorn 0.34.0 → 0.34.2

## [v0.20250407.0] - 2025-04-07

### Added
- Add openstack-core collection for streamlined OpenStack deployment
- Add CAPI 1.32 image support

### Changed
- Revise the Netbox Ironic integration with new synchronization approach and simplified state management
- Run letsencrypt after the loadbalancer in deployment sequence

### Fixed
- Allow power state to be None during removal of nodes from ironic
- Remove `redfish_port` from netbox/ironic sync as the redfish driver does not have this attribute

### Removed
- Remove CAPI 1.29 image support
- Remove `manage_device.py` and `manage_interface.py` action modules (functionality moved to tasks)

### Dependencies
- celery 5.4.0 → 5.5.0
- ghcr.io/astral-sh/uv 0.6.11 → 0.6.12
- kubernetes.core 5.1.0 → 5.2.0
- openstack-image-manager 0.20250314.0 → 0.20250407.0

## [v0.20250331.0] - 2025-03-31

### Added
- Stress validation playbook to osism-ansible environment

### Changed
- Switch container base image from Debian slim to Alpine
- Refactor to use centralized netbox, redis, and openstack connections from utils module
- Remove netbox image build and SBOM push from build playbook

### Fixed
- Fix tini entrypoint path for Alpine image (`/sbin/tini` instead of `/usr/bin/tini`)

### Dependencies
- ansible.netcommon 7.1.0 → 7.2.0
- kombu 5.5.1 → 5.5.2
- pytest-testinfra 10.1.1 → 10.2.2
- uv 0.6.10 → 0.6.11

## [v0.20250326.0] - 2025-03-26

### Added
- `--parallel` parameter to netbox manage command for parallel file processing
- `--delete` parameter to `manage images` command for deleting images
- `--no-wait` parameter to image and flavor management commands

### Changed
- Refactored image and flavor manager to use Celery tasks instead of subprocess calls
- Switched container build from pip to uv package manager
- Upgraded Python version from 3.12 to 3.13
- Simplified Containerfile by removing multi-stage build

### Fixed
- `--limit` parameter in netbox manage command now works correctly
- Removed unnecessary kombu workaround (fix included in kombu 5.5)

### Removed
- Old `netbox` command (deprecated `netbox:Run` class)

### Dependencies
- ansible-core 2.18.3 → 2.18.4
- ansible-runner 2.4.0 → 2.4.1
- community.docker 4.5.1 → 4.5.2
- community.general 10.4.0 → 10.5.0
- community.mysql 3.12.0 → 3.13.0
- deepdiff 8.3.0 → 8.4.2
- fastapi 0.115.11 → 0.115.12
- huey 2.5.2 → 2.5.3
- kombu 5.5.0 → 5.5.1
- pottery 3.0.0 → 3.0.1
- setuptools 76.0.0 → 78.1.0
- uv 0.6.9 → 0.6.10

## [v0.20250314.0] - 2025-03-14

### Added
- Integration with netbox-manager for NetBox device and configuration management

### Changed
- Replace NetBox subcommands with netbox-manager package

### Removed
- NetBox import script (`files/import/main.py`)
- NetBox action modules (check_configuration, deploy_configuration, diff_configuration, generate_configuration)
- NetBox CLI subcommands (manage, generate, deploy, diff, check, reconcile, import, sync, disable, enable, init, connect)
- osism-netbox Docker image stage from Containerfile

### Dependencies
- kombu 5.4.2 → 5.5.0
- openstack-flavor-manager 0.20241216.0 → 0.20250314.0
- openstack-image-manager 0.20241216.0 → 0.20250314.0
- openstacksdk 4.2.0 → 4.4.0

## [v0.20250312.0] - 2025-03-12

### Added
- REST API endpoint for baremetal notifications at `/notifications/baremetal` to allow sending baremetal notifications to another osism manager
- `OSISM_API_URL` setting for configuring remote notification forwarding
- `BaremetalEvents` class for handling baremetal notification events with structured handler lookup

### Changed
- Refactored notification handling in listener service to use reusable `BaremetalEvents` class instead of inline event handling
- Notifications can now be forwarded to a remote OSISM API with retry logic (up to 3 attempts with exponential backoff)

### Dependencies
- ansible-core 2.18.2 → 2.18.3
- cliff 4.8.0 → 4.9.1
- community.crypto 2.24.0 → 2.26.0
- community.docker 4.3.1 → 4.5.1
- community.general 10.3.0 → 10.4.0
- deepdiff 8.2.0 → 8.3.0
- fastapi 0.115.7 → 0.115.11
- jinja2 3.1.5 → 3.1.6
- keystoneauth1 5.9.1 → 5.10.0
- kubernetes 32.0.0 → 32.0.1
- netbox.netbox 3.20.0 → 3.21.0
- pip 25.0 → 25.0.1
- setuptools 75.8.0 → 76.0.0
- sqlmodel 0.0.22 → 0.0.24
- sushy 5.4.0 → 5.5.0

## [v0.20250219.0] - 2025-02-19

### Changed
- Use dtrack.osism.tech instead of osism.dtrack.regio.digital for Dependency-Track server

### Dependencies
- ansible-core 2.18.1 → 2.18.2
- clustershell 1.9.2 → 1.9.3
- community.crypto 2.22.3 → 2.24.0
- community.docker 4.2.0 → 4.3.1
- community.general 10.1.0 → 10.3.0
- community.mysql 3.11.0 → 3.12.0
- containers.podman 1.16.2 → 1.16.3
- deepdiff 8.1.1 → 8.2.0
- dtrack-auditor 1.4.0 → 1.5.0
- fastapi 0.115.6 → 0.115.7
- gitpython 3.1.43 → 3.1.44
- jinja2 3.1.4 → 3.1.5
- kubernetes 31.0.0 → 32.0.0
- kubernetes.core 5.0.0 → 5.1.0
- nornir 3.4.1 → 3.5.0
- openstack.cloud 2.3.1 → 2.4.1
- pip 24.3.1 → 25.0
- prompt-toolkit 3.0.48 → 3.0.50
- pydantic 1.10.19 → 1.10.21
- setuptools 75.6.0 → 75.8.0
- sushy 5.3.0 → 5.4.0

## [v0.20241219.2] - 2024-12-19

### Removed
- netbox-manager dependency due to incompatible Ansible version requirements across container images

## [v0.20241219.1] - 2024-12-19

### Fixed
- Wait for PyPI script now correctly handles grep exit code and version prefix stripping

## [v0.20241219.0] - 2024-12-19

### Added
- netbox-manager to requirements for NetBox management functionality

### Changed
- PyPI version check now uses curl and jq instead of pip for faster and more reliable package availability verification

### Dependencies
- community.rabbitmq 1.3.0 → 1.4.0
- openstack.cloud 2.3.0 → 2.3.1
