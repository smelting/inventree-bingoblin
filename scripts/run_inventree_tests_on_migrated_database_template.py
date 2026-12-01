"""Runs `manage.py test` (from InvenTree's directory) on a copy of a migrated test database instead of migrating anew.

Usage, inside the server-test environment of scripts/run_tests.sh: python run_inventree_tests_on_migrated_database_template.py
<template directory> <manage.py test arguments...>

Migrating InvenTree's test database takes most of a server-test run, yet the result depends only on the migration
files on disk: InvenTree's, those of the packages in the venv, and any of this plugin. The template is a test database
that Django's own test setup created and migrated, stored in the template directory under a name holding the
fingerprint of every one of those migration files (inventree_migration_fingerprint.py), so any change to them builds a
new template and an old one is never used.
Every run copies the template to a fresh working database in a temporary directory and tests it with --keepdb, so the
tests never write to the template and the worker clones of --parallel never outlive the run.

Python 3.14 starts worker processes with forkserver, which Django cannot clone an sqlite test database for, so the
launcher selects fork, under which each worker gets its own file copy of the working database.
"""

import multiprocessing
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from inventree_migration_fingerprint import migration_files_fingerprint

TEMPLATE_FILE_NAME_PREFIX = 'migrated-test-database-'
TEMPLATE_FILE_NAME_SUFFIX = '.sqlite3'


def build_migrated_template(settings, template_path: Path) -> None:
    """Lets Django's test runner create and migrate the test database at template_path, written to a temporary name
    first so an interrupted build never leaves a half-migrated template behind."""
    import django
    from django.test.utils import get_runner

    partial_template_path = template_path.with_suffix('.partial')
    partial_template_path.unlink(missing_ok=True)
    settings.DATABASES['default']['TEST']['NAME'] = str(partial_template_path)
    django.setup()
    test_runner = get_runner(settings)(interactive=False, keepdb=True, verbosity=1)
    test_runner.setup_test_environment()
    test_runner.setup_databases(aliases={'default'}, serialized_aliases=set())
    test_runner.teardown_test_environment()
    from django.db import connections

    connections.close_all()
    partial_template_path.replace(template_path)


def remove_templates_other_than(template_path: Path) -> None:
    for stale_template in template_path.parent.glob(f'{TEMPLATE_FILE_NAME_PREFIX}*{TEMPLATE_FILE_NAME_SUFFIX}'):
        if stale_template != template_path:
            stale_template.unlink()


def main() -> None:
    template_directory = Path(sys.argv[1])
    manage_py_test_arguments = sys.argv[2:]
    multiprocessing.set_start_method('fork')
    sys.argv = ['manage.py', 'test', *manage_py_test_arguments]
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'InvenTree.settings')
    from django.conf import settings

    template_directory.mkdir(parents=True, exist_ok=True)
    template_path = template_directory / f'{TEMPLATE_FILE_NAME_PREFIX}{migration_files_fingerprint(Path.cwd())}{TEMPLATE_FILE_NAME_SUFFIX}'
    if not template_path.exists():
        build_started = time.monotonic()
        print(f'Migrating a new test database template {template_path.name}', flush=True)
        remove_templates_other_than(template_path)
        build_migrated_template(settings, template_path)
        print(f'Test database template migrated in {time.monotonic() - build_started:.1f}s', flush=True)
        os.execv(sys.executable, [sys.executable, __file__, str(template_directory), *manage_py_test_arguments])

    with tempfile.TemporaryDirectory(prefix='bingoblin-server-tests-') as working_directory:
        working_database_path = Path(working_directory) / 'test-database.sqlite3'
        shutil.copyfile(template_path, working_database_path)
        settings.DATABASES['default']['TEST']['NAME'] = str(working_database_path)
        from django.core.management import execute_from_command_line

        try:
            execute_from_command_line([*sys.argv, '--keepdb'])
        except SystemExit as test_run_exit:
            exit_code = test_run_exit.code
        else:
            exit_code = 0
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
