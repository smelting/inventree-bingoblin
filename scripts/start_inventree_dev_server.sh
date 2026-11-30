#!/usr/bin/env bash
# Prepares (idempotently) and runs a throwaway InvenTree with the scan-import plugin active, data in .dev/e2e-data.
# Usage: start_inventree_dev_server.sh [--prepare-only]. Port from BROWSER_TEST_SERVER_PORT (default 8765).
# SCAN_IMPORT_BUNDLE_GIT_REF=<ref> serves the plugin's frontend bundle as committed at <ref> instead of the working tree.
# DigiKey API calls are answered from the recorded test responses unless SCAN_IMPORT_DEV_SERVER_DIGIKEY=live.
set -euo pipefail

source "$(dirname "$0")/browser_test_server_environment.sh"
inventree_target_version="${INVENTREE_TARGET_VERSION:-1.7.4}"
inventree_frontend_directory="$inventree_manage_py_directory/web/static/web"
inventree_frontend_tag_file="$inventree_frontend_directory/.vite/tag.txt"

if [ ! -x "$virtual_environment/bin/python" ]; then
    echo "No venv at $virtual_environment: run scripts/create_inventree_test_environment.sh first" >&2
    exit 1
fi
mkdir -p "$browser_test_data_directory"

if [ "$(cat "$inventree_frontend_tag_file" 2>/dev/null)" != "$inventree_target_version" ]; then
    (cd "$inventree_source" && invoke frontend-download --tag "$inventree_target_version")
fi
if [ "$(cat "$inventree_frontend_tag_file" 2>/dev/null)" != "$inventree_target_version" ]; then
    echo "InvenTree $inventree_target_version web frontend missing from $inventree_frontend_directory" >&2
    exit 1
fi

cd "$inventree_manage_py_directory"
python manage.py migrate --noinput -v 0
python manage.py shell -v 0 -c "import runpy; runpy.run_path('$repository_root/scripts/configure_inventree_for_browser_tests.py')"
python manage.py collectstatic --noinput --clear -v 0
python manage.py collectplugins -v 0
if [ -n "${SCAN_IMPORT_BUNDLE_GIT_REF:-}" ]; then
    collected_plugin_static_directory="$INVENTREE_STATIC_ROOT/plugins/scan-import"
    rm -rf "$collected_plugin_static_directory" && mkdir -p "$collected_plugin_static_directory"
    git -C "$repository_root" archive "$SCAN_IMPORT_BUNDLE_GIT_REF" inventree_scan_import/static \
        | tar -x -C "$collected_plugin_static_directory" --strip-components=2
    echo "Serving the scan-import bundle from git ref $SCAN_IMPORT_BUNDLE_GIT_REF"
fi

if [ "${1:-}" = "--prepare-only" ]; then
    exit 0
fi
echo "InvenTree $inventree_target_version serving $BROWSER_TEST_SERVER_URL (login $BROWSER_TEST_ADMIN_USERNAME / $BROWSER_TEST_ADMIN_PASSWORD)"
if [ "${SCAN_IMPORT_DEV_SERVER_DIGIKEY:-fake}" = "live" ]; then
    rm -f "$BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE"
    echo "DigiKey API calls go to the live DigiKey API; the browser tests refuse to run against this server"
    exec python manage.py runserver "127.0.0.1:$BROWSER_TEST_SERVER_PORT" --noreload --nothreading
fi
echo "DigiKey API calls are answered from the recorded responses (SCAN_IMPORT_DEV_SERVER_DIGIKEY=live for the real API)"
exec python "$fake_digikey_server_launcher" runserver "127.0.0.1:$BROWSER_TEST_SERVER_PORT" --noreload --nothreading
