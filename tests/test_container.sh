#!/usr/bin/env bash
# Build the same Dockerfile used by both release workflows; no registry push or secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
image="broadcastchannel-container-test:${GITHUB_RUN_ID:-local}-$$"
container=""
cleanup() {
  if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null || true; fi
  docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker build --pull --tag "$image" .
expected=$(python3 -c 'import json; print(json.load(open("package.json"))["packageManager"].removeprefix("pnpm@"))')
[[ "$(docker run --rm --network none --entrypoint pnpm "$image" --version)" == "$expected" ]]
# The actual production command must start listening without needing third-party traffic.
container=$(docker run --detach --network none --env CHANNEL=build-smoke "$image")
for attempt in $(seq 1 30); do
  if docker exec "$container" node -e 'const s=require("node:net").connect(4321,"127.0.0.1",()=>{s.end();process.exit(0)});s.on("error",()=>process.exit(1));s.setTimeout(1000,()=>process.exit(1))'; then
    echo "Container build, pinned pnpm and native entry point passed"
    exit 0
  fi
  sleep 1
done
echo "Container did not listen on the expected port" >&2
exit 1
