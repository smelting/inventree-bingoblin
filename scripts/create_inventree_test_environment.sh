#!/usr/bin/env bash
# Builds .dev/: an InvenTree checkout pinned to the target version plus a venv that can run its test runner against this plugin.
# PROVIDE_PLAYWRIGHT_CHROMIUM=false skips the Chromium download, for CI jobs that install it with its system deps themselves.
set -euo pipefail

INVENTREE_TARGET_VERSION="${INVENTREE_TARGET_VERSION:-1.7.4}"
PYTHON_VERSION="${PYTHON_VERSION:-3.14}"
PROVIDE_PLAYWRIGHT_CHROMIUM="${PROVIDE_PLAYWRIGHT_CHROMIUM:-true}"
repository_root="$(cd "$(dirname "$0")/.." && pwd)"
dev_directory="$repository_root/.dev"
inventree_source="$dev_directory/InvenTree"
virtual_environment="$dev_directory/venv"

mkdir -p "$dev_directory"
if [ ! -d "$inventree_source" ]; then
    git clone --quiet --depth 1 --branch "$INVENTREE_TARGET_VERSION" https://github.com/inventree/InvenTree.git "$inventree_source"
fi

uv venv --quiet --python "$PYTHON_VERSION" "$virtual_environment"
VIRTUAL_ENV="$virtual_environment" uv pip install --quiet -r "$inventree_source/src/backend/requirements-3.14.txt" -r "$inventree_source/src/backend/requirements-dev-3.14.txt"
VIRTUAL_ENV="$virtual_environment" uv pip install --quiet invoke nodejs-wheel-binaries
VIRTUAL_ENV="$virtual_environment" uv pip install --quiet -e "$repository_root"
VIRTUAL_ENV="$virtual_environment" uv pip install --quiet playwright pytest pytest-playwright zxing-cpp pillow
if [ "$PROVIDE_PLAYWRIGHT_CHROMIUM" = "true" ]; then
    "$virtual_environment/bin/playwright" install chromium
    "$repository_root/scripts/provide_chromium_system_libraries.sh"
fi
echo "InvenTree $INVENTREE_TARGET_VERSION test environment ready in $dev_directory"
