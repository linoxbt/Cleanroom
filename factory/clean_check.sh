#!/usr/bin/env bash
# clean_check.sh: does a committed folder build and start from a clean container
# with no network? (spec §7, AM-07 Q2, acceptance A9)
#
#   clean_check.sh <repo> <folder> [--ref HEAD] [--build-network allowed|forbidden]
#                  [--port P] [--health-path /] [--start-timeout 60]
#                  [--probe-image python:3.12-slim] [--log-dir DIR]
#
# 1. Fresh clone of <repo> into a temp dir, checkout <ref>. Structural checks:
#    Dockerfile and RUN.md present; no symlinks; no nested .git.
# 2. docker build --no-cache --network none. If that fails and the build network is
#    "allowed" (previous edition: "Builds may fetch dependencies"), rebuild with the
#    default network and record build=network. With "forbidden", that is a FAIL.
# 3. Run the image on an --internal docker network (no outbound access, the graded
#    isolated mode), with 2 vCPU and 2 GiB.
# 4. Health probe from a sidecar container on the same network: any HTTP answer
#    within the start timeout passes. If the product exits first, fail fast.
# 5. One-line verdict first. Exit 0 PASS, 1 FAIL, 3 usage/IO error.
#
# Build and run output goes to the log file, never to stdout.

set -uo pipefail

usage() { echo "USAGE $*"; echo "usage: clean_check.sh <repo> <folder> [options]" >&2; exit 3; }

[[ $# -ge 2 ]] || usage "repo and folder are required"
REPO=$1; FOLDER=$2; shift 2
REF=HEAD; BUILD_NETWORK=allowed; PORT=""; HEALTH_PATH=/; START_TIMEOUT=60
PROBE_IMAGE=${CLEAN_CHECK_PROBE_IMAGE:-python:3.12-slim}; LOG_DIR=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --ref) REF=${2:?}; shift 2 ;;
    --build-network) BUILD_NETWORK=${2:?}; shift 2 ;;
    --port) PORT=${2:?}; shift 2 ;;
    --health-path) HEALTH_PATH=${2:?}; shift 2 ;;
    --start-timeout) START_TIMEOUT=${2:?}; shift 2 ;;
    --probe-image) PROBE_IMAGE=${2:?}; shift 2 ;;
    --log-dir) LOG_DIR=${2:?}; shift 2 ;;
    *) usage "unknown option $1" ;;
  esac
done
[[ $FOLDER =~ ^[A-Za-z0-9._-]+$ && $FOLDER != . && $FOLDER != .. ]] || usage "invalid folder name: $FOLDER"
[[ $BUILD_NETWORK == allowed || $BUILD_NETWORK == forbidden ]] || usage "--build-network must be allowed or forbidden"
[[ -z $PORT || $PORT =~ ^[0-9]+$ ]] || usage "--port must be a number"
[[ $START_TIMEOUT =~ ^[0-9]+$ ]] || usage "--start-timeout must be whole seconds"
command -v docker >/dev/null && docker info >/dev/null 2>&1 || usage "docker is not available"
docker image inspect "$PROBE_IMAGE" >/dev/null 2>&1 || usage "probe image $PROBE_IMAGE is not present locally; pull it once on Day 0"

ID="cr-clean-$(date +%s)-$$-$RANDOM"
TMP=$(mktemp -d)
if [[ -n $LOG_DIR ]]; then mkdir -p "$LOG_DIR" || usage "cannot create $LOG_DIR"; LOG="$LOG_DIR/clean-check-$FOLDER.log"; else LOG="$TMP/clean-check.log"; fi
: > "$LOG"

cleanup() {
  docker rm -f "$ID-app" "$ID-probe" >/dev/null 2>&1
  docker network rm "$ID-net" >/dev/null 2>&1
  docker image rm -f "$ID:img" >/dev/null 2>&1
  rm -rf "$TMP"
}
trap cleanup EXIT

BUILD_MODE=none
verdict() {  # verdict PASS|FAIL detail...
  local v=$1; shift
  echo "CLEAN_CHECK $v folder=$FOLDER build=$BUILD_MODE $*"
  [[ -n $LOG_DIR ]] && echo "log=$LOG"
  [[ $v == PASS ]] && exit 0 || exit 1
}
log() { echo "+ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; }

# 1. fresh clone and structural checks
# The Builder's repository config can name programs (fsmonitor, hooks, filters): none runs here,
# and no system or global config, include, partial clone or lazy fetch is honoured.
HARDEN=(-c core.fsmonitor=false -c core.hooksPath=/dev/null -c core.untrackedCache=false
        -c diff.external= -c protocol.allow=never -c protocol.file.allow=always)
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_NO_LAZY_FETCH=1
unset GIT_DIR GIT_WORK_TREE GIT_CONFIG GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT GIT_EXTERNAL_DIFF
if [[ -e $REPO/.git/commondir || -f $REPO/.git || -L $REPO/.git ]] || \
   grep -Eiqs '^[[:space:]]*(\[[[:space:]]*include|(promisor|partialclone|partialclonefilter|worktreeconfig)[[:space:]]*=)' \
     "$REPO/.git/config" "$REPO/config"; then
  usage "$REPO uses a git pointer, include or partial clone; refusing to clone it"
fi
log git "${HARDEN[@]}" clone --quiet --no-local "$REPO" "$TMP/clone" || usage "cannot clone $REPO"
log git -C "$TMP/clone" "${HARDEN[@]}" -c advice.detachedHead=false checkout --quiet "$REF" || usage "ref $REF not found"
DIR="$TMP/clone/$FOLDER"
[[ -d $DIR ]] || verdict FAIL "reason=folder-missing-at-$REF"
[[ -f $DIR/Dockerfile ]] || verdict FAIL "reason=no-Dockerfile"
[[ -f $DIR/RUN.md ]] || verdict FAIL "reason=no-RUN.md"
[[ -z $(find "$DIR" -type l -print -quit) ]] || verdict FAIL "reason=symlink-in-folder"
[[ -z $(find "$DIR" -name .git -print -quit) ]] || verdict FAIL "reason=nested-.git"

# 2. build: offline first
if log docker build --no-cache --network none -t "$ID:img" "$DIR"; then
  BUILD_MODE=offline
elif [[ $BUILD_NETWORK == allowed ]]; then
  if log docker build --no-cache -t "$ID:img" "$DIR"; then
    BUILD_MODE=network
  else
    verdict FAIL "reason=build-failed"
  fi
else
  verdict FAIL "reason=offline-build-failed (build network forbidden)"
fi

if [[ -z $PORT ]]; then
  PORT=$(docker image inspect -f '{{range $p, $_ := .Config.ExposedPorts}}{{$p}} {{end}}' "$ID:img" | tr ' ' '\n' | grep -c . )
  if [[ $PORT != 1 ]]; then usage "image exposes $PORT ports; pass --port"; fi
  PORT=$(docker image inspect -f '{{range $p, $_ := .Config.ExposedPorts}}{{$p}}{{end}}' "$ID:img"); PORT=${PORT%%/*}
fi

# 3. run on an internal network: no outbound access
log docker network create --internal "$ID-net" || usage "cannot create an internal network"
log docker run -d --name "$ID-app" --network "$ID-net" --network-alias app --cpus 2 --memory 2g "$ID:img" \
  || verdict FAIL "reason=run-failed"

# 4. health probe from a sidecar on the same network
PROBE_SCRIPT='
import sys, time, urllib.request, urllib.error
host, port, path, timeout = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
start = time.monotonic()
while time.monotonic() - start < timeout:
    try:
        urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=2); break
    except urllib.error.HTTPError: break
    except Exception: time.sleep(0.25)
else:
    print("timeout"); sys.exit(1)
print(f"{time.monotonic() - start:.1f}")
'
log docker run -d --name "$ID-probe" --network "$ID-net" "$PROBE_IMAGE" python -c "$PROBE_SCRIPT" app "$PORT" "$HEALTH_PATH" "$START_TIMEOUT" \
  || usage "cannot start the probe sidecar"
while [[ $(docker inspect -f '{{.State.Running}}' "$ID-probe" 2>/dev/null) == true ]]; do
  if [[ $(docker inspect -f '{{.State.Running}}' "$ID-app" 2>/dev/null) != true ]]; then
    docker logs "$ID-app" >> "$LOG" 2>&1
    verdict FAIL "reason=exited-before-answering"
  fi
  sleep 0.5
done
CODE=$(docker wait "$ID-probe")
OUT=$(docker logs "$ID-probe" 2>&1 | tail -1)
docker logs "$ID-app" >> "$LOG" 2>&1
if [[ $CODE == 0 ]]; then
  verdict PASS "network=none ready_in=${OUT}s port=$PORT"
else
  verdict FAIL "reason=no-answer-within-${START_TIMEOUT}s"
fi
