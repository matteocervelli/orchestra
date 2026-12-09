#!/bin/sh
# Install as scratch-worktree after the repository mount is managed.
set -eu

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  printf '%s\n' 'Usage: scratch-worktree REPO NAME [START_POINT] (creates branch NAME)' >&2
  exit 2
fi
: "${ORCHESTRA_SCRATCH_DEVICE:?set ORCHESTRA_SCRATCH_DEVICE to the approved major:minor}"
repo=$(/usr/bin/git -C "$1" rev-parse --show-toplevel)
exec python3.12 -I -m orchestra.worktree_storage add \
  --repo "$repo" --name="$2" --start-point="${3:-HEAD}" \
  --scratch-mount="${ORCHESTRA_SCRATCH_MOUNT:-/scratch}" \
  --scratch-device="$ORCHESTRA_SCRATCH_DEVICE"
