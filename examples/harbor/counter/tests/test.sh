#!/bin/bash
set -eu
IFS= read -r state < state.json
reward=0
case "$state" in
    '{"count":7,'*) reward=1 ;;
esac
printf '{"reward":%s}\n' "$reward" > "${VERIFIER_LOGS:-/logs/verifier}/reward.json"
