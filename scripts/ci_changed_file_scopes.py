#!/usr/bin/env python3
"""Decides which test jobs of .github/workflows/tests.yml a change can affect, so CI skips the rest.

Every changed path is put in one scope. Any path outside the known scopes runs every test job, so a new kind of file is
never skipped by accident:
  inert     no test reads it: Markdown, docs/, LICENSE, .gitignore, issue templates, claude.yml
  frontend  frontend/ and bingoblin/static/ (the committed bundle): Page tests and Browser tests
  server    the rest of bingoblin/ (plugin code and its tests): Server tests and Browser tests
  unknown   everything else, plus dependency files even inside frontend/ (tests.yml, scripts/, e2e/, pyproject.toml,
          MANIFEST.in, package.json, lock files, .nvmrc): all three

Why frontend-only changes skip Server tests: the server tests only check that the plugin's route source matches
/static/plugins/bingoblin/ReceivePage(-hash).js; none reads bingoblin/static or the vite manifest.
Why Python-only changes skip Page tests: the page build (tsc, vitest, vite, bundle drift check) reads only frontend/,
and nothing in frontend/ reads Python.

Usage: ci_changed_file_scopes.py EVENT_NAME BASE_SHA HEAD_SHA  (writes run_* outputs to $GITHUB_OUTPUT and a reason table
to $GITHUB_STEP_SUMMARY when those are set, and always prints it)
"""
import fnmatch
import os
import subprocess
import sys
from dataclasses import dataclass

INERT_PATTERNS = (
    '*.md',
    'docs/*',
    '.github/workflows/claude.yml',
    'LICENSE',
    '.gitignore',
    '.github/ISSUE_TEMPLATE/*',
)
DEPENDENCY_PATTERNS = ('*package.json', '*package-lock.json', '*.nvmrc', '*.lock', '*requirements*.txt')
FRONTEND_PATTERNS = ('frontend/*', 'bingoblin/static/*')
SERVER_PATTERNS = ('bingoblin/*',)
EVENTS_THAT_ALWAYS_RUN_EVERYTHING = ('push', 'workflow_dispatch')


@dataclass(frozen=True)
class TestJobDecisions:
    run_page_tests: bool
    run_server_tests: bool
    run_browser_tests: bool
    reason: str


def scope_of(path: str) -> str:
    """fnmatch's '*' also matches '/', so 'docs/*' covers every depth and '*.md' covers Markdown anywhere."""
    if any(fnmatch.fnmatchcase(path, pattern) for pattern in DEPENDENCY_PATTERNS):
        return 'unknown'
    for scope, patterns in (('inert', INERT_PATTERNS), ('frontend', FRONTEND_PATTERNS), ('server', SERVER_PATTERNS)):
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns):
            return scope
    return 'unknown'


def decide(event_name: str, changed_paths: list[str]) -> TestJobDecisions:
    if event_name in EVENTS_THAT_ALWAYS_RUN_EVERYTHING:
        return TestJobDecisions(True, True, True, f'{event_name} event: every test job runs')
    if not changed_paths:
        return TestJobDecisions(True, True, True, 'no changed files found: every test job runs')
    scopes_by_path = {path: scope_of(path) for path in changed_paths}
    unknown_paths = sorted(path for path, scope in scopes_by_path.items() if scope == 'unknown')
    if unknown_paths:
        return TestJobDecisions(
            True, True, True, f'files outside the known scopes, every test job runs: {", ".join(unknown_paths)}'
        )
    scopes = set(scopes_by_path.values())
    page, server = 'frontend' in scopes, 'server' in scopes
    if not (page or server):
        return TestJobDecisions(False, False, False, 'only files no test reads changed: all test jobs skipped')
    if page and server:
        return TestJobDecisions(True, True, True, 'frontend and server files changed: every test job runs')
    if page:
        return TestJobDecisions(
            True, False, True, 'only frontend files changed: Server tests skipped (they never read the bundle)'
        )
    return TestJobDecisions(
        False, True, True, 'only server files changed: Page tests skipped (the page build never reads Python)'
    )


def changed_paths_between(base_sha: str, head_sha: str) -> list[str]:
    """Three-dot diff (changes since the merge base); --no-renames lists both sides of a rename."""
    output = subprocess.run(
        ['git', 'diff', '--name-only', '--no-renames', f'{base_sha}...{head_sha}'],
        check=True, capture_output=True, text=True,
    ).stdout
    return [line for line in output.splitlines() if line]


def summary_markdown(decisions: TestJobDecisions, changed_paths: list[str]) -> str:
    def verdict(runs: bool) -> str:
        return 'runs' if runs else 'skipped'

    lines = [
        '### Test jobs for this change',
        '',
        f'{decisions.reason}.',
        '',
        '| Job | Decision |',
        '| --- | --- |',
        f'| Page tests | {verdict(decisions.run_page_tests)} |',
        f'| Server tests | {verdict(decisions.run_server_tests)} |',
        f'| Browser tests | {verdict(decisions.run_browser_tests)} |',
        '',
        f'Changed files ({len(changed_paths)}):',
        *(f'- `{path}` ({scope_of(path)})' for path in changed_paths[:100]),
    ]
    return '\n'.join(lines) + '\n'


def main(arguments: list[str]) -> None:
    event_name, base_sha, head_sha = arguments
    changed_paths = [] if event_name in EVENTS_THAT_ALWAYS_RUN_EVERYTHING else changed_paths_between(base_sha, head_sha)
    decisions = decide(event_name, changed_paths)
    summary = summary_markdown(decisions, changed_paths)
    print(summary)
    outputs = {
        'run_page_tests': decisions.run_page_tests,
        'run_server_tests': decisions.run_server_tests,
        'run_browser_tests': decisions.run_browser_tests,
    }
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output_file:
            output_file.writelines(f'{name}={str(value).lower()}\n' for name, value in outputs.items())
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary_file:
            summary_file.write(summary)


if __name__ == '__main__':
    main(sys.argv[1:])
