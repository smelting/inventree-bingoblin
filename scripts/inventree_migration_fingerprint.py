"""A fingerprint of every Django migration an InvenTree database built from .dev/ runs, so a migrated database can be
kept as a template and reused for as long as, and only as long as, the fingerprint stays the same.

Run with the venv's python from InvenTree's manage.py directory, it prints the fingerprint; the test launchers import
migration_files_fingerprint() instead.
"""

import hashlib
import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent


def directories_holding_migrations(inventree_manage_py_directory: Path) -> list[Path]:
    """InvenTree's backend, the venv's site-packages and this plugin: every place a migration of the database lives."""
    site_packages_directories = sorted(
        {Path(each) for each in sys.path if each.endswith('site-packages') and Path(each).is_dir()}
    )
    return [inventree_manage_py_directory, REPOSITORY_ROOT / 'bingoblin', *site_packages_directories]


def migration_files_fingerprint(inventree_manage_py_directory: Path) -> str:
    """A hash of the path and contents of every migrations/*.py file, which together decide the migrated schema and
    the rows the migrations write."""
    fingerprint = hashlib.sha256()
    for directory in directories_holding_migrations(inventree_manage_py_directory):
        for migration_file in sorted(directory.rglob('migrations/*.py')):
            fingerprint.update(str(migration_file.relative_to(directory)).encode())
            fingerprint.update(hashlib.sha256(migration_file.read_bytes()).digest())
    return fingerprint.hexdigest()[:16]


if __name__ == '__main__':
    print(migration_files_fingerprint(Path(os.getcwd())))
