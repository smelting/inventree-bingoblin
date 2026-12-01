"""Unit tests for ci_changed_file_scopes.py. Run: python3 -m unittest discover -s scripts -p 'test_ci_*.py'"""
import unittest

from ci_changed_file_scopes import decide, scope_of


def runs(event: str, *paths: str) -> tuple[bool, bool, bool]:
    decisions = decide(event, list(paths))
    return decisions.run_page_tests, decisions.run_server_tests, decisions.run_browser_tests


EVERYTHING = (True, True, True)
NOTHING = (False, False, False)


class ChangedFileScopesTest(unittest.TestCase):
    def test_pushes_and_manual_runs_run_everything_even_for_docs(self):
        self.assertEqual(runs('push', 'README.md'), EVERYTHING)
        self.assertEqual(runs('workflow_dispatch'), EVERYTHING)

    def test_inert_files_skip_everything(self):
        for path in ('README.md', 'CLAUDE.md', 'bingoblin/tests/digikey_api_responses/README.md', 'docs/api/check.md',
                     'docs/images/scan-and-receive.png', '.github/workflows/claude.yml', 'LICENSE', '.gitignore',
                     '.github/ISSUE_TEMPLATE/bug.yml'):
            with self.subTest(path=path):
                self.assertEqual(runs('pull_request', path), NOTHING)

    def test_frontend_only_skips_server_tests(self):
        self.assertEqual(runs('pull_request', 'frontend/src/App.tsx'), (True, False, True))
        self.assertEqual(runs('pull_request', 'bingoblin/static/ReceivePage.js', 'README.md'), (True, False, True))

    def test_server_only_skips_page_tests(self):
        self.assertEqual(runs('pull_request', 'bingoblin/plugin.py'), (False, True, True))
        self.assertEqual(runs('pull_request', 'bingoblin/tests/test_x.py', 'docs/api/check.md'), (False, True, True))

    def test_frontend_and_server_run_everything(self):
        self.assertEqual(runs('pull_request', 'frontend/src/a.ts', 'bingoblin/plugin.py'), EVERYTHING)

    def test_build_and_test_infrastructure_runs_everything(self):
        for path in ('.github/workflows/tests.yml', 'scripts/run_tests.sh', 'e2e/conftest.py', 'pyproject.toml',
                     'MANIFEST.in', 'frontend/package-lock.json', 'frontend/package.json', 'frontend/.nvmrc', 'uv.lock', 'requirements.txt'):
            with self.subTest(path=path):
                self.assertEqual(runs('pull_request', path, 'README.md'), EVERYTHING)

    def test_one_unknown_file_among_safe_ones_runs_everything(self):
        self.assertEqual(runs('pull_request', 'README.md', 'new_top_level_file.cfg'), EVERYTHING)

    def test_other_workflows_and_lookalikes_are_not_inert(self):
        self.assertEqual(scope_of('.github/workflows/other.yml'), 'unknown')
        self.assertEqual(scope_of('README.md.py'), 'unknown')
        self.assertEqual(scope_of('LICENSE.txt'), 'unknown')

    def test_empty_change_list_runs_everything(self):
        self.assertEqual(runs('pull_request'), EVERYTHING)


if __name__ == '__main__':
    unittest.main()
