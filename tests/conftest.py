"""Shared fixtures: every test runs against a throw-away Applications dir,
a synthetic tracker workbook and a config file under pytest's tmp_path.

``HTP_CONFIG`` is pointed at a scratch config *before* ``backend`` is imported
so the module-level ``CONFIG_PATH`` already refers to it. The ``env`` fixture
rewrites that file per test and clears the ``settings()`` cache.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import tempfile
from datetime import date
from pathlib import Path

import pytest

_SCRATCH = Path(tempfile.mkdtemp(prefix="htp_tests_"))
os.environ["HTP_CONFIG"] = str(_SCRATCH / "htp.config.json")
os.environ["HTP_NO_REVEAL"] = "1"  # "Open in folder" never opens Explorer from a test
os.environ["HTP_NO_RECYCLE"] = "1"  # deletes are permanent here: test files never reach the Recycle Bin
os.environ.setdefault("HTP_NO_LOCK_WATCH", "1")  # avoid Windows watchdog ReadDirectoryChangesW teardown races in tests
atexit.register(shutil.rmtree, _SCRATCH, True)

from backend import config as config_mod  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.pipeline import Extraction, create_application  # noqa: E402
from backend.sessions.models import JevDerived  # noqa: E402
from scripts.dev.fixtures import (  # noqa: E402,F401
    HEADERS,
    LEGACY_HEADERS,
    PRE_COMPENSATION_HEADERS,
    PRE_LOCATION_HEADERS,
    PRE_POSTED_DATE_HEADERS,
    make_tracker,
)

POSTING = """Senior Backend Engineer - Acme Corp
Req ID: R-12345
Acme Corp is hiring a Senior Backend Engineer (remote, full-time).
Salary CAD 140,000-160,000 per year. Apply by 2026-12-01.
Contact: Jane Doe, jane.doe@acme.example
Please upload a resume and a cover letter as separate files.
"""


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Jev, Claude, OpenAI and the exchange rates are always faked: only this machine can be reached."""
    connect, lookup = socket.socket.connect, socket.getaddrinfo

    def check(host):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in (None, "", "127.0.0.1", "::1", "localhost"):
            pytest.fail(f"A test tried to reach {host}. Fake the provider (tests/test_sandbox.py `fake`), never call it.")

    def local_connect(self, address):
        check(address[0] if isinstance(address, tuple) else None)
        return connect(self, address)

    def local_lookup(host, *args, **kwargs):
        check(host)
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket, "getaddrinfo", local_lookup)


def write_config(path: Path, root: Path, **extra) -> dict:
    data = {
        "applications_dir": (root / "Applications").as_posix(),
        "tracker_path": (root / "Applications" / "tracker.xlsx").as_posix(),
        "candidate_name": "Test Candidate",
        "candidate_context_path": (root / "candidate_context.txt").as_posix(),
        "backups_keep": 3,
        # Nothing listens on port 9: a test that forgets to fake the rates/ollama fails fast, never online.
        "fx": {"base_url": "http://127.0.0.1:9/v1", "timeout_s": 1},
        "ollama": {"base_url": "http://127.0.0.1:9", "timeout_s": 2},
        "qa": {
            "bank_path": (root / "qa_bank.json").as_posix(),
            "pii_terms_path": (root / "pii_terms.json").as_posix(),
            "similarity_backend": "tfidf",
        },
        **extra,
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


@pytest.fixture
def env(tmp_path: Path) -> Settings:
    """Fresh Applications dir + tracker + config; returns the active ``Settings``."""
    make_tracker(tmp_path / "Applications" / "tracker.xlsx")
    (tmp_path / "candidate_context.txt").write_text(
        "Software developer with 4 years of Python and FastAPI experience. Built a job tracker.\n", encoding="utf-8"
    )
    write_config(config_mod.CONFIG_PATH, tmp_path)
    config_mod.settings.cache_clear()
    cfg = config_mod.settings()
    yield cfg
    config_mod.settings.cache_clear()


def sample_extraction(**overrides) -> Extraction:
    values = {
        "Requisition_ID": "R-12345",
        "Organization": "Acme Corp",
        "Position_Title": "Senior Backend Engineer",
        "Compensation": "CAD 140,000-160,000 / year",
        "Work_Mode": "Remote",
        "Employment_Type": "Permanent Full-time",
        "Deadline": date(2026, 12, 1),
        "Recruiter_Name": "Jane Doe",
        "Recruiter_Contact": "jane.doe@acme.example",
        "Role_Category": "Backend",
        "Subrole_Categories": "Backend, Cloud",
        "Position_Level": "Senior",
    }
    values.update(overrides)
    return Extraction(derived=JevDerived(upload_mode="separate_uploads", required_docs=["CoverLetter"]), values=values)


@pytest.fixture
def session(env: Settings):
    """One created application (folder + session.json + Excel row 2)."""
    s, report = create_application(
        env, posting_text=POSTING, posting_url="https://jobs.example/r-12345", extraction=sample_extraction(),
        manual={"Applied_Through": "LinkedIn", "Found_From": "HiringCafe"}, date_created=date(2026, 10, 11),
    )
    return s
