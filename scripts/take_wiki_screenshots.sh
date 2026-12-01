#!/usr/bin/env bash
# Takes the BinGoblin wiki's screenshots (e2e/wiki_screenshots.py) into the directory given, e.g.
#   ./scripts/take_wiki_screenshots.sh ../inventree-bingoblin.wiki/images
# Arguments after the directory go to pytest, e.g. -k label_digikey_conflict to take only those scenes.
# Uses the browser-test environment, its throwaway InvenTree and the recorded fake DigiKey, on port 8791 unless
# BROWSER_TEST_SERVER_PORT says otherwise, so a browser-test server on 8765 is left alone. Never part of a test run.
set -euo pipefail

if [ $# -lt 1 ]; then
    echo "usage: $0 <output directory for the PNGs> [pytest arguments]" >&2
    exit 2
fi
mkdir -p "$1"
export WIKI_SCREENSHOT_OUTPUT_DIRECTORY="$(cd "$1" && pwd)"
shift
export BROWSER_TEST_SERVER_PORT="${BROWSER_TEST_SERVER_PORT:-8791}"
export BROWSER_TEST_PYTEST_TARGET=e2e/wiki_screenshots.py
exec "$(dirname "$0")/run_browser_tests.sh" -p no:cacheprovider "$@"
