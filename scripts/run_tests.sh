#!/usr/bin/env bash
# Runs the plugin's tests inside the pinned InvenTree checkout built by create_inventree_test_environment.sh, one worker
# process per CPU, on a copy of a test database migrated once and kept in .dev/test-data (see
# run_inventree_tests_on_migrated_database_template.py). Arguments go to `manage.py test` (default: bingoblin) and come
# after the default --parallel, so e.g. `--parallel 1` runs in one process.
set -euo pipefail

repository_root="$(cd "$(dirname "$0")/.." && pwd)"
dev_directory="$repository_root/.dev"
test_data_directory="$dev_directory/test-data"
mkdir -p "$test_data_directory"

export INVENTREE_CONFIG_FILE="$test_data_directory/config.yaml"
export INVENTREE_SECRET_KEY_FILE="$test_data_directory/secret_key.txt"
export INVENTREE_OIDC_PRIVATE_KEY_FILE="$test_data_directory/oidc.pem"
export INVENTREE_DB_ENGINE=sqlite3
export INVENTREE_DB_NAME="$test_data_directory/database.sqlite3"
export INVENTREE_MEDIA_ROOT="$test_data_directory/media"
export INVENTREE_STATIC_ROOT="$test_data_directory/static"
export INVENTREE_BACKUP_DIR="$test_data_directory/backup"
export INVENTREE_PLUGINS_ENABLED=True
export INVENTREE_PLUGIN_TESTING=True
export INVENTREE_PLUGIN_TESTING_SETUP=True
export INVENTREE_DEBUG=False

cd "$dev_directory/InvenTree/src/backend/InvenTree"
"$dev_directory/venv/bin/python" "$repository_root/scripts/run_inventree_tests_on_migrated_database_template.py" \
    "$test_data_directory" --noinput --parallel auto "${@:-bingoblin}"
