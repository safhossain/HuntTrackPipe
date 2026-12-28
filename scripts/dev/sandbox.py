"""Run the whole app on throwaway data with fake providers.

    npm run sandbox               # start and keep running (Ctrl+C to stop)
    npm run sandbox -- --stop     # stop one running in the background
    npm run sandbox -- --smoke    # start, run the API checks, stop

Never touches ``JobHunting/``, ``htp.config.json`` or real API keys, and uses its
own ports so it can run beside ``npm run dev``.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

from . import fake_providers

REPO = Path(__file__).resolve().parents[2]
MARKER = ".htp-sandbox"  # only a directory holding this file is ever deleted


def posting(title: str, org: str, req: str, extra: str = "") -> str:
    return (
        f"{title} - {org}\nReq ID: {req}\nLocation: Toronto, Canada\n"
        f"{org} is hiring a {title} (hybrid, full-time). You will build Python and SQL services.\n"
        "Salary: CAD 90,000-110,000 per year\nApply by 2027-03-31\n"
        "Contact: Sam Example, sam@example.test\n"
        "Please upload a resume and a cover letter as separate files.\n" + extra
    )


# (title, org, req, days since applied or None, status, outcome)
SAMPLES = (
    ("Backend Developer", "Northwind Labs", "NW-101", None, "Not Applied", "Pending"),
    ("Data Analyst", "Fabrikam", "FB-202", 3, "Applied", "Pending"),
    ("Junior Full-Stack Developer", "Contoso", "CT-303", 40, "Applied", "Pending"),  # saved as Ghosted
    ("Senior Backend Engineer", "Initech", "IT-404", 20, "Technical Interview", "Pending"),
    ("QA Engineer", "Umbrella Software", "UM-505", 30, "Applied", "Rejected"),
    ("DevOps Engineer", "Globex", "GX-606", 15, "Final Round", "Offer"),
    ("Systems Analyst", "Hooli", "HL-808", 35, "Applied", "Pending"),  # re-applied below
)
# (Location_Country, Location_Region, Location_City) per sample, in the canonical format.
LOCATIONS = (
    ("Canada", "ON", "Toronto"),
    ("Canada", "ON", "Mississauga"),
    ("Canada", "QC", "Montreal"),
    ("Canada", "ON; QC", "Toronto; Montreal"),
    ("United States; Canada", None, None),
    ("Canada", "ON", "Toronto"),
    ("Canada", "BC", "Burnaby"),
)


def seed(root: Path, provider: str, fake_url: str) -> None:
    """Config, tracker and applications in ``root``. HTP_CONFIG must already point there."""
    import pymupdf

    from backend.compensation import compensation_values, parse_bands
    from backend.config import load_settings
    from backend.excel.tracker import Tracker
    from backend.files.manager import FileManager
    from backend.pipeline import Extraction, create_application
    from backend.sessions.models import JevDerived, Limit, Question
    from backend.sessions.store import SessionStore

    apps = root / "Applications"
    config = {
        "applications_dir": apps.as_posix(),
        "tracker_path": (apps / "job_application_tracker.xlsx").as_posix(),
        "candidate_name": "Sandbox Candidate",
        "candidate_context_path": (root / "candidate_context.txt").as_posix(),
        "jev": {"base_url": fake_url},
        "fx": {"base_url": f"{fake_url}/v1"},
        "ollama": {"base_url": fake_url},
        "llm": {"extract_provider": provider},
        "qa": {
            "bank_path": (root / "qa_bank.json").as_posix(),
            "pii_terms_path": (root / "pii_terms.json").as_posix(),
            "similarity_backend": "tfidf",
        },
    }
    (root / "htp.config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (root / "candidate_context.txt").write_text(
        "Fictional developer. Four years of Python, FastAPI and SQL.\n", encoding="utf-8")
    (root / "new_posting.txt").write_text(
        posting("Platform Developer", "Tailspin Toys", "TS-707"), encoding="utf-8")

    from .fixtures import make_tracker

    cfg = load_settings(root / "htp.config.json")
    make_tracker(cfg.tracker_abs)

    sessions = []
    today = date.today()
    for (title, org, req, age, status, outcome), (country, region, city) in zip(SAMPLES, LOCATIONS, strict=True):
        text = posting(title, org, req)
        found = fake_providers.parse_posting(text)
        values = {
            "Requisition_ID": req, "Organization": org, "Position_Title": title,
            "Location_City": city, "Location_Country": country, "Location_Region": region,
            "Compensation": found["compensation"], "Work_Mode": "Hybrid",
            "Employment_Type": "Permanent Full-time", "Role_Category": "Backend",
            "Subrole_Categories": "Python, SQL", "Position_Level": found["position_level"],
            **compensation_values(found["compensation"], "Canada"),
        }
        applied = None if age is None else today - timedelta(days=age)
        session, _ = create_application(
            cfg, posting_text=text, posting_url=f"https://jobs.example.test/{req}",
            extraction=Extraction(derived=JevDerived(upload_mode="separate_uploads"), values=values,
                                  pay_bands=parse_bands(found["compensation"], "Canada")),
            manual={"Applied_Date": applied, "Application_Status": status, "Outcome": outcome,
                    "Applied_Through": "LinkedIn", "Found_From": "HiringCafe"},
            date_created=applied or today,
        )
        sessions.append(session)

    # One application with questions and files, so those tabs have something to show.
    store, files = SessionStore(apps), FileManager(cfg)
    busy = store.load(sessions[1].folder)
    busy.qa.questions = [
        Question(text="Why do you want to work here?", limit=Limit(unit="chars", value=300)),
        Question(text="Describe a project you are proud of.", status="answered",
                 answer="A fictional job tracker.", model="manual"),
    ]
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Sandbox resume")
    files.add_input_bytes(busy, "resume.pdf", doc.tobytes())
    files.add_input_bytes(busy, "cover-letter.txt", b"Sandbox cover letter")
    files.add_input_bytes(busy, "transcript.png", doc[0].get_pixmap(dpi=40).tobytes("png"))
    store.save(busy)

    # One re-applied application, and one folder HTP does not manage.
    old = sessions[-1]
    Tracker(cfg.tracker_abs).write_row(
        old.folder, {"Reapplied_Date": today - timedelta(days=2), "Outcome": "Pending"},
        force_columns={"Reapplied_Date", "Outcome"})
    (apps / "manual-folder").mkdir()


def prepare_dir(root: Path, keep: bool) -> bool:
    """Make ``root`` ready. Returns True when it still needs sample data."""
    if root.exists():
        if not (root / MARKER).is_file():
            raise SystemExit(f"{root} exists and is not a sandbox; refusing to touch it.")
        if keep and (root / "htp.config.json").is_file():
            return False
        shutil.rmtree(root)
    root.mkdir(parents=True)
    (root / MARKER).write_text("Created by scripts/dev/sandbox.py; safe to delete.\n", encoding="utf-8")
    return True


def require_free(port: int) -> None:
    try:
        with socket.create_connection(("localhost", port), timeout=0.5):
            pass
    except OSError:
        return
    raise SystemExit(f"Port {port} is already in use. Stop whatever is on it or pass another port.")


def kill_children_with_parent():
    """On Windows, killing this script would otherwise leave the servers running.
    Put ourselves in a job object: children inherit it, and it ends them all when
    our handle closes, however we die."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                    ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    ok = ok and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
    if not ok:
        print(f"warning: could not tie the servers to this process (error {ctypes.get_last_error()})")
    # The handle is deliberately never closed: process exit closes it.


def wait_ready(url: str, children: list[subprocess.Popen], timeout_s: float = 60) -> None:
    import httpx

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if any(c.poll() is not None for c in children):
            raise SystemExit("A server exited during start-up; see its output above.")
        try:
            if httpx.get(f"{url}/api/health", timeout=2, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"The app did not answer at {url} within {timeout_s:.0f} s.")


def smoke(url: str, root: Path) -> None:
    """One pass through the main flows, via the UI's proxy. Raises on the first failure."""
    import httpx

    with httpx.Client(base_url=f"{url}/api", timeout=60, trust_env=False) as http:
        def call(label: str, method: str, path: str, **kwargs):
            r = http.request(method, path, **kwargs)
            if r.status_code >= 400:
                raise SystemExit(f"FAIL {label}: HTTP {r.status_code} {r.text[:500]}")
            print(f"ok   {label}")
            return r.json()

        text = (root / "new_posting.txt").read_text(encoding="utf-8")
        ex = call("extract", "POST", "/extract", json={"posting_text": text})
        assert ex["values"]["Organization"] == "Tailspin Toys", ex["values"]
        made = call("create application", "POST", "/sessions", json={
            "posting_text": text, "extraction": ex, "allow_duplicate": True})
        folder = made["session"]["folder"]
        detail = call("read back row", "GET", f"/sessions/{folder}")
        assert detail["row"]["Requisition_ID"] == "TS-707", detail["row"]
        call("re-extract", "POST", f"/sessions/{folder}/reextract", json={})
        qa = call("add question", "POST", f"/sessions/{folder}/qa/questions",
                  json={"questions": [{"text": "Why us?"}]})
        qa = call("answer question", "POST", f"/sessions/{folder}/qa/answer", json={})
        assert qa["qa"]["questions"][0]["status"] == "answered", qa
        busy = next(s for s in call("list sessions", "GET", "/sessions")["sessions"] if "Fabrikam" in s["folder"])
        call("combine files to PDF", "POST", f"/sessions/{busy['folder']}/files/combine", json={})
        call("delete application", "DELETE", f"/sessions/{folder}")


def stop(fake_port: int) -> int:
    import httpx

    try:
        httpx.post(f"http://127.0.0.1:{fake_port}/__stop", timeout=5, trust_env=False).raise_for_status()
    except httpx.HTTPError:
        print("No sandbox is running.")
        return 1
    print("Sandbox stopping.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts.dev.sandbox", description=__doc__.splitlines()[0])
    p.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "htp_sandbox")
    p.add_argument("--keep", action="store_true", help="reuse the data (and provider) from the last run")
    p.add_argument("--smoke", action="store_true", help="run the API checks and exit")
    p.add_argument("--stop", action="store_true", help="stop the sandbox using --fake-port")
    p.add_argument("--provider", choices=("anthropic", "openai"), default="anthropic")
    p.add_argument("--api-port", type=int, default=8110)
    p.add_argument("--ui-port", type=int, default=5280)
    p.add_argument("--fake-port", type=int, default=8111)
    p.add_argument("--log-file", type=Path, help="write the servers' output here instead of the console")
    a = p.parse_args(argv)
    if a.stop:
        return stop(a.fake_port)

    for port in (a.api_port, a.ui_port, a.fake_port):
        require_free(port)
    node = shutil.which("node")
    vite = REPO / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        raise SystemExit("Node or the frontend dependencies are missing (npm --prefix frontend install).")

    root = a.dir.resolve()
    fresh = prepare_dir(root, a.keep)
    fake = fake_providers.start(a.fake_port)
    fake_url = f"http://127.0.0.1:{a.fake_port}"

    env = dict(os.environ)
    for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS"):
        env.pop(name, None)
    env.update(fake_providers.provider_env(fake_url))
    env.update({
        "HTP_CONFIG": str(root / "htp.config.json"),
        "HTP_API_PORT": str(a.api_port),
        "HTP_UI_PORT": str(a.ui_port),
        "HTP_VITE_CACHE": str(root / ".vite"),  # not shared with a running `npm run dev`
        "NO_PROXY": "127.0.0.1,localhost",
        "HTP_NO_REVEAL": "1",  # "Open in folder" logs instead of opening Explorer
        "HTP_NO_RECYCLE": "1",  # throwaway data is deleted outright, not sent to the Recycle Bin
    })
    os.environ["HTP_CONFIG"] = env["HTP_CONFIG"]  # before the first `backend` import
    if fresh:
        seed(root, a.provider, fake_url)

    kill_children_with_parent()
    children: list[subprocess.Popen] = []
    log = None
    if a.log_file:
        a.log_file.parent.mkdir(parents=True, exist_ok=True)
        log = open(a.log_file, "ab")
    output = {"stdout": log, "stderr": log}  # None: the console
    try:
        children.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(a.api_port),
             "--log-level", "warning"], cwd=REPO, env=env, **output))
        wait_ready(f"http://127.0.0.1:{a.api_port}", children)  # before Vite, so it logs no proxy errors
        children.append(subprocess.Popen([node, str(vite)], cwd=REPO / "frontend", env=env, **output))
        url = f"http://localhost:{a.ui_port}"
        wait_ready(url, children)
        if a.smoke:
            smoke(url, root)
            print("smoke passed")
            return 0
        print(
            f"\nSandbox ready\n  UI      {url}\n  API     http://127.0.0.1:{a.api_port}\n  data    {root}\n"
            f"  posting {root / 'new_posting.txt'}\n  log     {root / 'Applications' / '.htp_logs' / 'htp.log'}\n"
            f"  Simulate Excel being open: create {root / 'Applications' / '~$job_application_tracker.xlsx'}\n"
            "  Restart after editing backend/ (add --keep to keep the data). \n"
            "  Stop: Ctrl+C, or `npm run sandbox -- --stop` from another shell.",
            flush=True,
        )
        while all(c.poll() is None for c in children):
            if fake.stop_requested.wait(0.5):
                return 0
        return 1
    except KeyboardInterrupt:
        return 0
    except SystemExit:
        if log:  # a failed start: show why, the caller may not know about the log
            print(a.log_file.read_text(encoding="utf-8", errors="replace")[-3000:], file=sys.stderr)
        raise
    finally:
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
        fake.shutdown()
        if log:
            log.close()


if __name__ == "__main__":
    raise SystemExit(main())
