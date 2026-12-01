#!/usr/bin/env bash
# Runs the Playwright browser tests in e2e/ headless against InvenTree 1.7.4 with this plugin active.
# Reuses a server already answering on BROWSER_TEST_SERVER_PORT (default 8765); otherwise prepares and starts one,
# and stops it afterwards. The server it starts answers DigiKey API calls from the recorded responses
# (scripts/run_inventree_server_with_fake_digikey.py). Extra arguments go to pytest, e.g. -k recorded, --headed, -x, or
# --test-shard 2/3 to run every third test (CI runs three shards, each on its own runner and server).
# BROWSER_TEST_PYTEST_TARGET (default e2e) is what pytest collects; scripts/take_wiki_screenshots.sh points it elsewhere.
set -euo pipefail

source "$(dirname "$0")/browser_test_server_environment.sh"
server_log="$browser_test_data_directory/server.log"
started_server_pid=""

stop_started_server() {
    if [ -n "$started_server_pid" ]; then
        kill "$started_server_pid" 2>/dev/null || true
        wait "$started_server_pid" 2>/dev/null || true
    fi
}
trap stop_started_server EXIT

server_is_answering() {
    curl --silent --fail --output /dev/null --max-time 2 "$BROWSER_TEST_SERVER_URL/api/"
}

if server_is_answering; then
    if [ -n "${BINGOBLIN_BUNDLE_GIT_REF:-}" ]; then
        echo "A server is already running on $BROWSER_TEST_SERVER_URL; stop it to serve the bundle from $BINGOBLIN_BUNDLE_GIT_REF" >&2
        exit 1
    fi
    echo "Reusing the InvenTree server already running at $BROWSER_TEST_SERVER_URL"
else
    "$repository_root/scripts/start_inventree_dev_server.sh" --prepare-only
    mkdir -p "$browser_test_data_directory"
    (cd "$inventree_manage_py_directory" && exec python "$fake_digikey_server_launcher" runserver "127.0.0.1:$BROWSER_TEST_SERVER_PORT" --noreload --nothreading) \
        >"$server_log" 2>&1 &
    started_server_pid=$!
    for _ in $(seq 120); do
        server_is_answering && break
        if ! kill -0 "$started_server_pid" 2>/dev/null; then
            echo "InvenTree server exited during startup, see $server_log" >&2
            exit 1
        fi
        sleep 0.5
    done
    server_is_answering || { echo "InvenTree server did not answer within 60 s, see $server_log" >&2; exit 1; }
fi

cd "$repository_root"
python -m pytest "${BROWSER_TEST_PYTEST_TARGET:-e2e}" --browser chromium --output "$repository_root/e2e/test-results" "$@"
