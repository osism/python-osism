# Renovate updates these two lines together, see .github/renovate.json
ARG PYTHON_VERSION=3.13.18
ARG ALPINE_VERSION=3.24
ARG IMAGE=registry.osism.tech/dockerhub/python

FROM ${IMAGE}:${PYTHON_VERSION}-alpine${ALPINE_VERSION}

ENV PYTHONWARNINGS="ignore::UserWarning"

COPY . /src
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /usr/local/bin/uv

COPY files/data  /data
COPY files/change.sh /change.sh
COPY files/run-ansible-console.sh /run-ansible-console.sh
COPY requirements.yml /ansible/requirements.yml

ENV CLUSTERSHELL_CFGDIR=/etc/clustershell/
COPY files/clustershell/clush.conf /etc/clustershell/clush.conf
COPY files/clustershell/groups.conf /etc/clustershell/groups.conf

COPY files/sonic/port_config/ /etc/sonic/port_config/
COPY files/sonic/config_db.json /etc/sonic/config_db.json

COPY files/netbox-manager/settings.toml /usr/local/config/settings.toml

COPY files/redfish-profiles/ /etc/redfish/

COPY files/redfishMockupCreate.py /

RUN apk add --no-cache bash

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN <<EOF
set -e
set -x

# install required packages
apk add --no-cache --virtual .build-deps \
  build-base \
  gcc \
  linux-headers \
  musl-dev \
  openldap-dev
apk add --no-cache \
  aria2 \
  cdrkit \
  coreutils \
  git \
  less \
  openssh-client \
  procps \
  skopeo \
  tini

# fetch openstack-project-manager and openstack-simple-stress, whose
# requirements are installed together with everything else below
git clone --depth 1 https://github.com/osism/openstack-project-manager.git /openstack-project-manager
rm -rf /openstack-project-manager/.git
git clone --depth 1 https://github.com/osism/openstack-simple-stress.git /openstack-simple-stress
rm -rf /openstack-simple-stress/.git

# install python-osism and all python packages in a single resolution;
# the pins in python-osism's own requirement files override the pins of
# the bundled tools
uv pip install --no-cache --system \
  --overrides /src/requirements.txt \
  --overrides /src/requirements.openstackclient.txt \
  --overrides /src/requirements.ansible.txt \
  --overrides /src/requirements.overrides.txt \
  -r /src/requirements.txt \
  -r /src/requirements.openstackclient.txt \
  -r /src/requirements.ansible.txt \
  -r /src/requirements.openstack-image-manager.txt \
  -r /src/requirements.openstack-flavor-manager.txt \
  -r /src/requirements.netbox-manager.txt \
  -r /src/requirements.sonic.txt \
  -r /openstack-project-manager/requirements.txt \
  -r /openstack-simple-stress/requirements.txt \
  /src

# install ansible collections; both files list Git repositories only, and
# --offline fails the build on a missing dependency instead of asking Galaxy
mkdir -p /ansible/logs
ansible-galaxy collection install -v -f --offline -r /ansible/requirements.yml -p /usr/share/ansible/collections
ansible-galaxy collection install -v -f --offline -r /usr/local/lib/python*/site-packages/netbox_manager/requirements.yml -p /usr/share/ansible/collections
ln -s /usr/share/ansible/collections /ansible/collections

# copy image definitions for the openstack-image-manager
git clone --depth 1 https://github.com/osism/openstack-image-manager.git /openstack-image-manager
mkdir -p /etc/images
ln -s /opt/configuration/environments/openstack /etc/openstack
cp /openstack-image-manager/etc/images/* /etc/images
rm -rf /openstack-image-manager

# install openstack-resource-manager
git clone --depth 1 https://github.com/osism/openstack-resource-manager.git /openstack-resource-manager
rm -rf /openstack-resource-manager/.git

# add tests
git clone --depth 1 https://github.com/osism/tests.git /tests
rm -rf /tests/.git

# install SCS compliance check tests (only Tests/ directory)
git clone --depth 1 https://github.com/SovereignCloudStack/standards.git /tmp/scs-standards
cp -r /tmp/scs-standards/Tests /scs-tests
rm -rf /tmp/scs-standards

# prepare use of clustershell
ln -s /ansible/inventory/clustershell /etc/clustershell/groups.d

# create /etc/sonic/export directory
mkdir -p /etc/sonic/export

# cleanup
apk del .build-deps
rm -rf \
  /src \
  /tmp/* \
  /usr/share/doc/* \
  /usr/share/man/* \
  /var/tmp/*

uv pip install --no-cache --system pyclean==3.0.0
pyclean /usr
uv pip uninstall --system pyclean
EOF

ENTRYPOINT ["/sbin/tini", "--"]
