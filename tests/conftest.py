"""pytest configuration and shared fixtures for the RE2 test suite.

Adds src/ and REwww/ to sys.path so that modules can be imported without
installation.  The Flask app is constructed once per session; each test
gets its own isolated run log via a tmp_path-backed RUNLOG_PATH.
"""

import importlib.util
import os
import sys
import pytest

# ── Resolve repo root regardless of where pytest is invoked from ───────────────
REPO = os.path.normpath(os.path.join(os.path.dirname(__file__), '..'))

# Insert at position 0 so repo copies take priority over any installed versions.
sys.path.insert(0, os.path.join(REPO, 'src'))
sys.path.insert(0, os.path.join(REPO, 'REwww'))

# ── Bootstrap the Flask app ────────────────────────────────────────────────────
# app.py self-configures STYLES_DIR, PROJECTS_TOML, and RUNLOG_PATH using
# its own __file__ location (REwww/), so those paths are correct without
# any extra configuration here.
from app import app as _flask_app   # noqa: E402  (must come after sys.path setup)
import runlog as _runlog             # noqa: E402

_flask_app.config['TESTING'] = True


# ── Marker registration ────────────────────────────────────────────────────────
def pytest_configure(config):
    config.addinivalue_line(
        'markers',
        'slow: marks tests that run a full RE reconstruction (may take minutes)',
    )


# ── REgtk's tests where GTK is not installed ───────────────────────────────────
# REgtk needs PyGObject (the module gi), which CI and a plain pip install do not
# have. A test module that cannot be imported for that reason alone is skipped,
# not counted as an error, so a new REgtk test does not need its own
# pytest.importorskip('gi') to keep CI green. Where gi is installed, nothing
# changes: an import error there is a real error.
GTK_MISSING = importlib.util.find_spec('gi') is None


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    outcome = yield
    report = outcome.get_result()
    if (GTK_MISSING and report.failed and isinstance(collector, pytest.Module)
            and "No module named 'gi'" in str(report.longrepr)):
        report.outcome = 'skipped'
        report.longrepr = (str(collector.path), 0,
                           'Skipped: needs GTK (PyGObject, module gi), which is not installed')


# ── Session-scoped app ─────────────────────────────────────────────────────────
@pytest.fixture(scope='session')
def app():
    """Return the Flask application (shared across the whole test session)."""
    return _flask_app


# ── Function-scoped test client with isolated run log ─────────────────────────
@pytest.fixture
def client(app, tmp_path):
    """Flask test client whose run log is redirected to a temporary file.

    This prevents tests from polluting (or depending on) the real runs.toml.
    """
    original_path = _runlog.RUNLOG_PATH
    _runlog.RUNLOG_PATH = str(tmp_path / 'runs.toml')
    with app.test_client() as c:
        yield c
    _runlog.RUNLOG_PATH = original_path


# ── Convenience constants exposed to test modules ──────────────────────────────
@pytest.fixture(scope='session')
def repo_root():
    return REPO
