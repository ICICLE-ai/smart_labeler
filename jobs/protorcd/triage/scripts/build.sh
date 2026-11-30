#!/usr/bin/env bash
# Build the triage image and push it to the registry.
#
#   scripts/build.sh <tag>            build for linux/amd64 and push IMAGE:<tag>
#   scripts/build.sh <tag> --local    build for this machine only, no push (to test with docker run)
#   scripts/build.sh <tag> --force    push even if IMAGE:<tag> already exists
#
# IMAGE defaults to ghcr.io/icicle-ai/protorcd-triage. Log in once before pushing:
#   echo <github token with write:packages> | docker login ghcr.io -u <github user> --password-stdin
#
# NRP and EKS nodes are x86_64. A plain `docker build` on an Apple-silicon Mac makes an
# arm64 image that fails there with "exec format error", hence --platform linux/amd64.
set -euo pipefail

die() { echo "build.sh: $*" >&2; exit 1; }

here=$(cd "$(dirname "$0")/.." && pwd)
image=${IMAGE:-ghcr.io/icicle-ai/protorcd-triage}
tag=""
local_only=0
force=0
for arg in "$@"; do
    case $arg in
        --local) local_only=1 ;;
        --force) force=1 ;;
        -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
        -*) die "unknown option $arg" ;;
        *) [ -z "$tag" ] || die "one tag only"; tag=$arg ;;
    esac
done
[ -n "$tag" ] || die "usage: scripts/build.sh <tag> [--local] [--force]"
[ "$tag" != latest ] || die "use a version tag (e.g. 1.0.0); deploys pin one exact tag"

revision=$(git -C "$here" rev-parse --short HEAD 2>/dev/null || echo unknown)
if ! git -C "$here" diff --quiet HEAD -- . 2>/dev/null; then
    echo "build.sh: warning: uncommitted changes in $(basename "$here")/ go into this image" >&2
fi

if [ "$local_only" = 1 ]; then
    docker build --build-arg VERSION="$tag" --build-arg REVISION="$revision" -t "$image:$tag" "$here"
    echo
    echo "Built $image:$tag for this machine. Try it with:"
    echo "  docker run --rm -p 8000:8000 -v protorcd-triage-data:/data -e TRIAGE_API_TOKEN=dev $image:$tag"
    echo "  open http://localhost:8000/docs"
    exit 0
fi

# Tags are immutable: a running pod and its rollback must keep meaning the same image.
if [ "$force" = 0 ] && docker buildx imagetools inspect "$image:$tag" >/dev/null 2>&1; then
    die "$image:$tag already exists. Pick a new tag, or pass --force to replace it."
fi

docker buildx build --platform linux/amd64 \
    --build-arg VERSION="$tag" --build-arg REVISION="$revision" \
    -t "$image:$tag" --push "$here"

echo
echo "Pushed $image:$tag ($(docker buildx imagetools inspect "$image:$tag" | awk '/^Digest:/ {print $2; exit}'))"
echo "Deploy it: set TAG=$tag in k8s/<nrp|aws>/settings.env, then scripts/deploy.sh <nrp|aws>"
