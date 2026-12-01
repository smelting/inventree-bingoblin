"""Runs InvenTree's manage.py (from its directory) with every DigiKey API request answered by e2e/fake_digikey_api.py,
every LCSC request by e2e/fake_lcsc_api.py and every Mouser request by e2e/fake_mouser_api.py, so the browser tests
never reach any supplier.

Usage, inside the browser-test environment: python run_inventree_server_with_fake_digikey.py runserver 127.0.0.1:8765
While it runs, BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE holds its process id, so the browser tests can refuse to give
DigiKey credentials to a server that would pass them to the live API.
"""

import atexit
import os
import signal
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / 'e2e'))
sys.path.insert(0, os.getcwd())

from fake_digikey_api import install_fake_digikey_into_requests  # noqa: E402
from fake_lcsc_api import install_fake_lcsc_into_requests  # noqa: E402
from fake_mouser_api import install_fake_mouser_into_requests  # noqa: E402


def write_marker_file_naming_this_process(marker_file: Path) -> None:
    marker_file.parent.mkdir(parents=True, exist_ok=True)
    marker_file.write_text(str(os.getpid()), encoding='utf-8')

    def remove_marker_file_if_still_ours():
        if marker_file.is_file() and marker_file.read_text(encoding='utf-8').strip() == str(os.getpid()):
            marker_file.unlink()

    atexit.register(remove_marker_file_if_still_ours)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def main() -> None:
    install_fake_digikey_into_requests()
    install_fake_lcsc_into_requests()
    install_fake_mouser_into_requests()
    write_marker_file_naming_this_process(Path(os.environ['BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE']))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'InvenTree.settings')
    from django.core.management import execute_from_command_line

    execute_from_command_line(['manage.py', *sys.argv[1:]])


if __name__ == '__main__':
    main()
