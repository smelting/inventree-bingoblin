#!/usr/bin/env bash
# Makes Playwright's Chromium start without root: any shared library it lacks is fetched with `apt-get download`
# (Debian/Ubuntu, no sudo) and unpacked into .dev/chromium-system-libraries, which browser_test_server_environment.sh
# puts on LD_LIBRARY_PATH. The proper fix is `sudo .dev/venv/bin/playwright install-deps chromium`.
set -euo pipefail

source "$(dirname "$0")/browser_test_server_environment.sh"
library_root="$dev_directory/chromium-system-libraries"
chromium_binary="$(python - <<'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as playwright:
    print(playwright.chromium.executable_path)
PY
)"
headless_shell_binaries=("$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell)
missing_libraries="$(for binary in "$chromium_binary" "${headless_shell_binaries[@]}"; do
    [ -x "$binary" ] && ldd "$binary" | awk '/not found/ {print $1}'
done | sort -u)"
if [ -z "$missing_libraries" ]; then
    echo "Chromium has every shared library it needs"
    exit 0
fi

declare -A debian_package_by_library=(
    [libnspr4.so]=libnspr4 [libplc4.so]=libnspr4 [libplds4.so]=libnspr4
    [libnss3.so]=libnss3 [libnssutil3.so]=libnss3 [libsmime3.so]=libnss3
    [libasound.so.2]=libasound2 [libatk-1.0.so.0]=libatk1.0-0 [libatk-bridge-2.0.so.0]=libatk-bridge2.0-0
    [libcups.so.2]=libcups2 [libdrm.so.2]=libdrm2 [libxkbcommon.so.0]=libxkbcommon0 [libXcomposite.so.1]=libxcomposite1
    [libXdamage.so.1]=libxdamage1 [libXfixes.so.3]=libxfixes3 [libXrandr.so.2]=libxrandr2 [libgbm.so.1]=libgbm1
    [libpango-1.0.so.0]=libpango-1.0-0 [libcairo.so.2]=libcairo2 [libatspi.so.0]=libatspi2.0-0
)
packages=()
for library in $missing_libraries; do
    package="${debian_package_by_library[$library]:-}"
    if [ -z "$package" ]; then
        echo "No known package provides $library; run: sudo $virtual_environment/bin/playwright install-deps chromium" >&2
        exit 1
    fi
    packages+=("$package")
done

download_directory="$library_root/debs"
mkdir -p "$download_directory"
(cd "$download_directory" && apt-get download $(printf '%s\n' "${packages[@]}" | sort -u))
for package_file in "$download_directory"/*.deb; do
    dpkg-deb -x "$package_file" "$library_root/root"
done
echo "Unpacked $(printf '%s ' "${packages[@]}" | tr ' ' '\n' | sort -u | tr '\n' ' ')into $library_root (no root needed)"
