#!/usr/bin/env bash
# Prepares (idempotently) and runs a throwaway InvenTree with the bingoblin plugin active, data in .dev/e2e-data.
# A new database starts as a copy of .dev/e2e-data/migrated-database-<fingerprint>.sqlite3, the database as first
# migrated, for as long as the migration files keep that fingerprint (scripts/inventree_migration_fingerprint.py).
# Usage: start_inventree_dev_server.sh [--prepare-only]. Port from BROWSER_TEST_SERVER_PORT (default 8765).
# BINGOBLIN_BUNDLE_GIT_REF=<ref> serves the plugin's frontend bundle as committed at <ref> instead of the working tree.
# DigiKey API calls are answered from the recorded test responses unless BINGOBLIN_DEV_SERVER_DIGIKEY=live.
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
migrated_database_template="$browser_test_data_directory/migrated-database-$(python "$repository_root/scripts/inventree_migration_fingerprint.py").sqlite3"
database_is_new=false
if [ ! -f "$INVENTREE_DB_NAME" ]; then
    database_is_new=true
    if [ -f "$migrated_database_template" ]; then
        cp "$migrated_database_template" "$INVENTREE_DB_NAME"
    fi
fi
python manage.py migrate --noinput -v 0
if [ "$database_is_new" = true ] && [ ! -f "$migrated_database_template" ]; then
    find "$browser_test_data_directory" -maxdepth 1 -name 'migrated-database-*.sqlite3' -delete
    cp "$INVENTREE_DB_NAME" "$migrated_database_template.partial"
    mv "$migrated_database_template.partial" "$migrated_database_template"
fi
python manage.py shell -v 0 -c "import runpy; runpy.run_path('$repository_root/scripts/configure_inventree_for_browser_tests.py')"
python manage.py collectstatic --noinput --clear -v 0
python manage.py collectplugins -v 0
if [ -n "${BINGOBLIN_BUNDLE_GIT_REF:-}" ]; then
    collected_plugin_static_directory="$INVENTREE_STATIC_ROOT/plugins/bingoblin"
    rm -rf "$collected_plugin_static_directory" && mkdir -p "$collected_plugin_static_directory"
    git -C "$repository_root" archive "$BINGOBLIN_BUNDLE_GIT_REF" bingoblin/static \
        | tar -x -C "$collected_plugin_static_directory" --strip-components=2
    echo "Serving the bingoblin bundle from git ref $BINGOBLIN_BUNDLE_GIT_REF"
fi

if [ "${1:-}" = "--prepare-only" ]; then
    exit 0
fi
echo "InvenTree $inventree_target_version serving $BROWSER_TEST_SERVER_URL (login $BROWSER_TEST_ADMIN_USERNAME / $BROWSER_TEST_ADMIN_PASSWORD)"
if [ "${BINGOBLIN_DEV_SERVER_DIGIKEY:-fake}" = "live" ]; then
    rm -f "$BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE"
    echo "DigiKey API calls go to the live DigiKey API; the browser tests refuse to run against this server"
    exec python manage.py runserver "127.0.0.1:$BROWSER_TEST_SERVER_PORT" --noreload --nothreading
fi
echo "DigiKey API calls are answered from the recorded responses (BINGOBLIN_DEV_SERVER_DIGIKEY=live for the real API)"
exec python "$fake_digikey_server_launcher" runserver "127.0.0.1:$BROWSER_TEST_SERVER_PORT" --noreload --nothreading
