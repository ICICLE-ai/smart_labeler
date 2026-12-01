#!/usr/bin/env bash
# Deploy the triage service to NRP or AWS (EKS).
#
#   scripts/deploy.sh nrp|aws             apply k8s/<target> with k8s/<target>/settings.env
#   scripts/deploy.sh nrp|aws --dry-run   print the manifests it would apply; touches no cluster
#   scripts/deploy.sh nrp|aws --yes       skip the confirmation prompt
#
# The first deploy to a namespace also creates the protorcd-triage secret, from
# TRIAGE_API_TOKEN in your environment (never from a file in git):
#   TRIAGE_API_TOKEN=$(openssl rand -hex 32) scripts/deploy.sh nrp
# Later deploys leave the secret alone. To change the token, delete the secret first.
#
# Only one deployment may serve at a time: each has its own volume, and sessions live in
# the pod. Moving between NRP and AWS starts from an empty volume unless you copy /data.
set -euo pipefail

die() { echo "deploy.sh: $*" >&2; exit 1; }

here=$(cd "$(dirname "$0")/.." && pwd)
target=""
dry_run=0
assume_yes=0
for arg in "$@"; do
    case $arg in
        nrp|aws) [ -z "$target" ] || die "one target only"; target=$arg ;;
        --dry-run) dry_run=1 ;;
        --yes|-y) assume_yes=1 ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) die "unknown argument $arg" ;;
    esac
done
[ -n "$target" ] || die "usage: scripts/deploy.sh nrp|aws [--dry-run] [--yes]"

overlay=$here/k8s/$target
settings=$overlay/settings.env
[ -f "$settings" ] || die "missing $settings. Copy $(basename "$settings").example next to it and fill it in."

KUBE_CONTEXT="" NAMESPACE="" IMAGE="" TAG="" IMAGE_PULL_SECRET="" STORAGE_CLASS="" INGRESS_HOST="" ACM_CERT_ARN=""
# shellcheck disable=SC1090
. "$settings"

[ -n "$NAMESPACE" ] || die "set NAMESPACE in $settings"
[ -n "$IMAGE" ] || die "set IMAGE in $settings"
[ -n "$TAG" ] || die "set TAG in $settings (the tag scripts/build.sh pushed)"
[ "$TAG" != latest ] || die "TAG=latest is not allowed; use the exact tag you built"
[ -n "$STORAGE_CLASS" ] || die "set STORAGE_CLASS in $settings"
if [ "$target" = nrp ]; then
    [ -n "$INGRESS_HOST" ] || die "set INGRESS_HOST in $settings"
fi
if grep -q '^TRIAGE_API_TOKEN=' "$settings"; then
    die "remove TRIAGE_API_TOKEN from $settings: it belongs in the secret (see scripts/deploy.sh --help)"
fi

kc() { kubectl ${KUBE_CONTEXT:+--context "$KUBE_CONTEXT"} "$@"; }

# Kustomize only takes relative paths to other kustomizations, so the generated one sits
# beside the overlays (git-ignored) and points at ../<target>.
work=$(mktemp -d "$here/k8s/.deploy.XXXXXX")
trap 'rm -rf "$work"' EXIT

# Every TRIAGE_* and S3_* setting goes into the pod's ConfigMap. Its name gets a content
# hash, so changing a setting restarts the pod with the new values.
grep -E '^(TRIAGE|S3)_[A-Z0-9_]*=' "$settings" > "$work/triage.env" || true

{
    cat <<EOF
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: $NAMESPACE
labels:
  - pairs: {app.kubernetes.io/name: protorcd-triage}
resources:
  - ../$target
images:
  - name: protorcd-triage
    newName: $IMAGE
    newTag: "$TAG"
configMapGenerator:
  - name: protorcd-triage-config
    envs: [triage.env]
patches:
  - target: {kind: PersistentVolumeClaim, name: protorcd-triage-data}
    patch: |-
      - op: replace
        path: /spec/storageClassName
        value: $STORAGE_CLASS
EOF
    if [ -n "$IMAGE_PULL_SECRET" ]; then
        cat <<EOF
  - target: {kind: Deployment, name: protorcd-triage}
    patch: |-
      - op: add
        path: /spec/template/spec/imagePullSecrets
        value: [{name: $IMAGE_PULL_SECRET}]
EOF
    fi
    if [ "$target" = nrp ]; then
        cat <<EOF
  - target: {kind: Ingress, name: protorcd-triage}
    patch: |-
      - op: replace
        path: /spec/rules/0/host
        value: $INGRESS_HOST
      - op: replace
        path: /spec/tls/0/hosts/0
        value: $INGRESS_HOST
EOF
    fi
    if [ "$target" = aws ] && [ -n "$ACM_CERT_ARN" ]; then
        # The NLB ends TLS on 443 and forwards plain TCP to the pod.
        cat <<EOF
  - target: {kind: Service, name: protorcd-triage-lb}
    patch: |-
      - op: add
        path: /metadata/annotations/service.beta.kubernetes.io~1aws-load-balancer-ssl-cert
        value: $ACM_CERT_ARN
      - op: add
        path: /metadata/annotations/service.beta.kubernetes.io~1aws-load-balancer-ssl-ports
        value: "443"
      - op: add
        path: /spec/ports/-
        value: {name: https, port: 443, targetPort: http}
EOF
    fi
} > "$work/kustomization.yaml"

kubectl kustomize "$work" > "$work/rendered.yaml"

if [ "$dry_run" = 1 ]; then
    cat "$work/rendered.yaml"
    exit 0
fi

context=${KUBE_CONTEXT:-$(kubectl config current-context 2>/dev/null || echo "(none)")}
echo "Deploying $IMAGE:$TAG to $target"
echo "  context:   $context"
echo "  namespace: $NAMESPACE"
if [ "$assume_yes" = 0 ]; then
    read -r -p "Continue? [y/N] " answer
    case $answer in y|Y|yes) ;; *) die "cancelled" ;; esac
fi

if [ "$target" = aws ] && ! kc get namespace "$NAMESPACE" >/dev/null 2>&1; then
    kc create namespace "$NAMESPACE"
fi

if ! kc -n "$NAMESPACE" get secret protorcd-triage >/dev/null 2>&1; then
    [ -n "${TRIAGE_API_TOKEN:-}" ] || die "no protorcd-triage secret in $NAMESPACE yet. Rerun with TRIAGE_API_TOKEN set, e.g.
  TRIAGE_API_TOKEN=\$(openssl rand -hex 32) scripts/deploy.sh $target
and give Smart Labeler's server the same value."
    # Through a file, not --from-literal, so the token never shows up in `ps`.
    umask 077
    printf 'TRIAGE_API_TOKEN=%s\n' "$TRIAGE_API_TOKEN" > "$work/secret.env"
    kc -n "$NAMESPACE" create secret generic protorcd-triage --from-env-file="$work/secret.env"
    echo "Created secret protorcd-triage. Set the same TRIAGE_API_TOKEN on Smart Labeler's server."
fi

kc -n "$NAMESPACE" apply -f "$work/rendered.yaml"
echo "Waiting for the pod (a new volume can take a few minutes to attach)…"
kc -n "$NAMESPACE" rollout status deployment/protorcd-triage --timeout=15m

if [ "$target" = nrp ]; then
    public="https://$INGRESS_HOST"
else
    echo "Waiting for the load balancer's address…"
    lb=""
    for _ in $(seq 60); do
        lb=$(kc -n "$NAMESPACE" get svc protorcd-triage-lb -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)
        [ -n "$lb" ] && break
        sleep 5
    done
    [ -n "$lb" ] || die "the load balancer has no address after 5 minutes. Check: kubectl -n $NAMESPACE describe svc protorcd-triage-lb (is the AWS Load Balancer Controller installed?)"
    if [ -n "$ACM_CERT_ARN" ]; then
        public="https://<the hostname on your ACM certificate, CNAME to $lb>"
    else
        public="http://$lb  (no TLS: put CloudFront in front, or set ACM_CERT_ARN)"
    fi
fi

echo
echo "Deployed $IMAGE:$TAG."
echo "  Health:           curl -fsS ${public%% *}/healthz"
echo "Smart Labeler server settings:"
if [ "$target" = nrp ]; then
    echo "  TRIAGE_SERVICE_URL=http://protorcd-triage   (server in $NAMESPACE; else $public)"
else
    echo "  TRIAGE_SERVICE_URL=$public"
fi
echo "  TRIAGE_PUBLIC_URL=$public"
echo "  TRIAGE_API_TOKEN=<the token in the protorcd-triage secret>"
