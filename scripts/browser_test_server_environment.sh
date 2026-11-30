# Sourced, not run: the INVENTREE_* environment of the throwaway InvenTree instance that the browser tests drive.
repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dev_directory="$repository_root/.dev"
browser_test_data_directory="$dev_directory/e2e-data"
inventree_source="$dev_directory/InvenTree"
inventree_manage_py_directory="$inventree_source/src/backend/InvenTree"
virtual_environment="$dev_directory/venv"
chromium_local_system_libraries="$dev_directory/chromium-system-libraries/root/usr/lib/x86_64-linux-gnu"

export BROWSER_TEST_SERVER_PORT="${BROWSER_TEST_SERVER_PORT:-8765}"
export BROWSER_TEST_SERVER_URL="http://127.0.0.1:$BROWSER_TEST_SERVER_PORT"
export BROWSER_TEST_ADMIN_USERNAME="${BROWSER_TEST_ADMIN_USERNAME:-admin}"
export BROWSER_TEST_ADMIN_PASSWORD="${BROWSER_TEST_ADMIN_PASSWORD:-bingoblin-e2e-throwaway}"
export BROWSER_TEST_USER_WITHOUT_PART_ADD_USERNAME="${BROWSER_TEST_USER_WITHOUT_PART_ADD_USERNAME:-clerk-without-part-add}"
export BROWSER_TEST_USER_WITHOUT_PART_ADD_PASSWORD="${BROWSER_TEST_USER_WITHOUT_PART_ADD_PASSWORD:-bingoblin-e2e-clerk-throwaway}"
export BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE="$browser_test_data_directory/fake_digikey_server.pid"
fake_digikey_server_launcher="$repository_root/scripts/run_inventree_server_with_fake_digikey.py"

export INVENTREE_CONFIG_FILE="$browser_test_data_directory/config.yaml"
export INVENTREE_SECRET_KEY_FILE="$browser_test_data_directory/secret_key.txt"
export INVENTREE_OIDC_PRIVATE_KEY_FILE="$browser_test_data_directory/oidc.pem"
export INVENTREE_PLUGIN_FILE="$browser_test_data_directory/plugins.txt"
export INVENTREE_DB_ENGINE=sqlite3
export INVENTREE_DB_NAME="$browser_test_data_directory/database.sqlite3"
export INVENTREE_MEDIA_ROOT="$browser_test_data_directory/media"
export INVENTREE_STATIC_ROOT="$browser_test_data_directory/static"
export INVENTREE_BACKUP_DIR="$browser_test_data_directory/backup"
export INVENTREE_SITE_URL="$BROWSER_TEST_SERVER_URL"
export INVENTREE_ALLOWED_HOSTS="127.0.0.1,localhost"
export INVENTREE_PLUGINS_ENABLED=True
export INVENTREE_PLUGIN_NOINSTALL=True
export INVENTREE_AUTO_UPDATE=False
export INVENTREE_DEBUG=False
# The tests arrange and check data over REST in bursts, as the admin the browser is logged in as: no API throttling.
export INVENTREE_THROTTLE_USER=none
export INVENTREE_THROTTLE_ANON=none
export INVENTREE_LOG_LEVEL="${INVENTREE_LOG_LEVEL:-ERROR}"
export PATH="$virtual_environment/bin:$PATH"
if [ -d "$chromium_local_system_libraries" ]; then
    export LD_LIBRARY_PATH="$chromium_local_system_libraries${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
