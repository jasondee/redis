#!/usr/bin/env bash
set -euo pipefail
export ANSIBLE_INVENTORY="$PWD/inventories/qa/hosts.yml" ANSIBLE_NOCOLOR=1
unset KUBECONFIG K8S_AUTH_API_KEY KUBERNETES_SERVICE_HOST
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sha256sum -c schemas/SHA256SUMS
yamllint .
ansible-lint --offline --nocolor playbooks roles inventories tasks
for env in sandbox qa production; do
  ansible-inventory -i "inventories/$env/hosts.yml" --graph
done
for play in playbooks/*.yml playbooks/operations/*.yml; do
  ansible-playbook -i inventories/qa/hosts.yml "$play" --syntax-check
done
for profile in core extended; do
  python monitoring/build.py "$profile" > "$tmp/$profile.yml"
  promtool check rules "$tmp/$profile.yml"
done
cp monitoring/series.yml "$tmp/"
(cd "$tmp" && promtool test rules series.yml)
python -m pytest -q tests/unit tests/test_replay.py
REDIS_DISPOSABLE= REDIS_DISRUPTIVE= python -m pytest -q -rs tests/integration
echo 'Skipped live and disruptive integration suites. No OpenShift environment contacted.'
