"""Run HuntTrackPipe in fast single-process serve mode (default) or hot-reload dev mode.

    python scripts/app.py                 # serve built UI + API on :18421 (auto-rebuilds if stale)
    python scripts/app.py --open          # ...and open the app in your browser once ready
    python scripts/app.py --build         # force a fresh frontend build before serving
    python scripts/app.py --dev           # hot-reload dev mode (API :8010, Vite :5180)

Any Python can start this script; it automatically re-execs with HuntTrackPipe's
project venv (HTP_PYTHON -> .python-path -> .venv), so manual venv activation is never needed.
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FRONTEND = REPO / "frontend"
DIST_DIR = FRONTEND / "dist"
DEFAULT_SERVE_PORT = int(os.environ.get("HTP_PORT") or 18421)
DEFAULT_DEV_API_PORT = int(os.environ.get("HTP_API_PORT") or 8010)
DEFAULT_DEV_UI_PORT = int(os.environ.get("HTP_UI_PORT") or 5180)

_FRONTEND_WATCH_FILES = (
    "index.html",
    "package.json",
    "package-lock.json",
    "vite.config.ts",
    "tsconfig.json",
    "tsconfig.app.json",
)


def _enforce_user_only() -> None:
    if (os.environ.get("CLAUDECODE") or os.environ.get("CURSOR_AGENT")) and not os.environ.get("HTP_REAL_APP"):
        sys.exit(
            "This starts the real app, on the real applications and the user's own ports.\n"
            "Use `npm run sandbox` (throwaway data, fake providers, http://localhost:5280) instead.\n"
            "Only if the user asked for the real app: set HTP_REAL_APP=1."
        )


def _venv_python() -> str:
    candidates: list[Path] = []
    if os.environ.get("HTP_PYTHON"):
        candidates.append(Path(os.environ["HTP_PYTHON"]))
    path_file = REPO / ".python-path"
    if path_file.is_file():
        lines = path_file.read_text(encoding="utf-8").splitlines()
        if lines and lines[0].strip():
            candidates.append(Path(lines[0].strip()))
    candidates.extend([
        REPO / ".venv" / "Scripts" / "python.exe",
        REPO / ".venv" / "bin" / "python",
    ])
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def _reexec_in_venv() -> None:
    if os.environ.get("_HTP_IN_VENV") == "1":
        return
    target = _venv_python()
    if Path(sys.executable).resolve() == Path(target).resolve():
        return
    env = {**os.environ, "_HTP_IN_VENV": "1"}
    raise SystemExit(subprocess.call([target, *sys.argv], env=env))


def _newest_frontend_mtime() -> float:
    newest = 0.0
    for name in _FRONTEND_WATCH_FILES:
        p = FRONTEND / name
        if p.is_file():
            newest = max(newest, p.stat().st_mtime)
    src = FRONTEND / "src"
    if src.is_dir():
        for p in src.rglob("*"):
            if p.is_file():
                newest = max(newest, p.stat().st_mtime)
    public = FRONTEND / "public"
    if public.is_dir():
        for p in public.rglob("*"):
            if p.is_file():
                newest = max(newest, p.stat().st_mtime)
    return newest


def _dist_is_stale() -> bool:
    index = DIST_DIR / "index.html"
    if not index.is_file():
        return True
    return _newest_frontend_mtime() > index.stat().st_mtime


def _build_frontend() -> None:
    node = shutil.which("node")
    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        sys.exit("Node or frontend dependencies are missing. Run: npm --prefix frontend install")
    print("Building HuntTrackPipe frontend (frontend/dist/ is missing or outdated)...", flush=True)
    t0 = time.perf_counter()
    res = subprocess.run([node, str(vite), "build"], cwd=FRONTEND)
    if res.returncode != 0:
        sys.exit(res.returncode)
    print(f"Frontend built in {time.perf_counter() - t0:.2f}s.", flush=True)


def _health_ok(url: str, timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _port_in_use(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _open_when_ready(url: str, stop_event: threading.Event, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not stop_event.is_set() and time.monotonic() < deadline:
        if _health_ok(url):
            webbrowser.open(url)
            return
        stop_event.wait(0.15)


def _wait_ready(url: str, children: list[subprocess.Popen], timeout_s: float = 60.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if any(c.poll() is not None for c in children):
            sys.exit("A server exited during start-up; see output above.")
        if _health_ok(url):
            return
        time.sleep(0.15)
    sys.exit(f"Server did not answer at {url}/api/health within {timeout_s:.0f}s.")


def _kill_children_with_parent() -> None:
    """Attach this process to a Windows Job Object so children exit cleanly with us."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
            ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
            ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return
    info = Extended()
    info.basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())


def _run_serve(args: argparse.Namespace) -> int:
    port = args.port
    url = f"http://127.0.0.1:{port}"
    if _port_in_use(port):
        if _health_ok(url):
            print(f"HuntTrackPipe is already running at {url}", flush=True)
            if args.open:
                webbrowser.open(url)
            return 0
        sys.exit(f"Port {port} is already in use by another program. Pass --port to choose another.")

    if args.build or _dist_is_stale():
        _build_frontend()

    os.chdir(REPO)
    sys.path.insert(0, str(REPO))
    os.environ["HTP_SERVE_UI"] = "1"
    os.environ["HTP_BG_STARTUP"] = "1"
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    stop_open = threading.Event()
    if args.open:
        threading.Thread(target=_open_when_ready, args=(url, stop_open), daemon=True).start()

    print(f"HuntTrackPipe -> {url}  (Ctrl+C to stop)", flush=True)
    import uvicorn

    try:
        uvicorn.run("backend.main:app", host="127.0.0.1", port=port)
    except KeyboardInterrupt:
        pass
    finally:
        stop_open.set()
    return 0


def _run_dev(args: argparse.Namespace) -> int:
    api_port = args.api_port
    ui_port = args.ui_port
    for port in (api_port, ui_port):
        if _port_in_use(port):
            sys.exit(f"Port {port} is already in use. Stop whatever is using it or override the port.")

    node = shutil.which("node")
    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        sys.exit("Node or frontend dependencies are missing. Run: npm --prefix frontend install")

    _kill_children_with_parent()
    py_path = os.pathsep.join([str(REPO), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    env = {
        **os.environ,
        "PYTHONPATH": py_path,
        "PYTHONIOENCODING": os.environ.get("PYTHONIOENCODING") or "utf-8",
        "HTP_API_PORT": str(api_port),
        "HTP_UI_PORT": str(ui_port),
        "HTP_SERVE_UI": "0",
        "HTP_BG_STARTUP": "1",
    }
    children: list[subprocess.Popen] = []
    try:
        api_url = f"http://127.0.0.1:{api_port}"
        ui_url = f"http://localhost:{ui_port}"
        print(f"HuntTrackPipe dev -> UI {ui_url}  API {api_url}  (Ctrl+C to stop)", flush=True)
        children.append(
            subprocess.Popen(
                [
                    sys.executable, "-m", "uvicorn", "backend.main:app",
                    "--reload", "--reload-dir", "backend",
                    "--host", "127.0.0.1", "--port", str(api_port),
                ],
                cwd=REPO,
                env=env,
            )
        )
        # Wait for the API before starting Vite so open browser tabs never trigger proxy errors.
        _wait_ready(api_url, children)
        children.append(subprocess.Popen([node, str(vite)], cwd=FRONTEND, env=env))
        if args.open:
            stop_open = threading.Event()
            threading.Thread(target=_open_when_ready, args=(ui_url, stop_open), daemon=True).start()
        while all(c.poll() is None for c in children):
            time.sleep(0.25)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()


def main(argv: list[str] | None = None) -> int:
    _enforce_user_only()
    _reexec_in_venv()
    parser = argparse.ArgumentParser(description="Run HuntTrackPipe (serve mode by default, --dev for hot reload).")
    parser.add_argument("--dev", action="store_true", help="run hot-reload backend + Vite dev server")
    parser.add_argument("--port", type=int, default=DEFAULT_SERVE_PORT, help=f"serve port (default {DEFAULT_SERVE_PORT})")
    parser.add_argument("--api-port", type=int, default=DEFAULT_DEV_API_PORT, help=f"dev API port (default {DEFAULT_DEV_API_PORT})")
    parser.add_argument("--ui-port", type=int, default=DEFAULT_DEV_UI_PORT, help=f"dev UI port (default {DEFAULT_DEV_UI_PORT})")
    parser.add_argument("--build", action="store_true", help="force rebuilding frontend/dist")
    parser.add_argument("--open", action="store_true", help="open the app in the default browser once ready")
    args = parser.parse_args(argv)
    return _run_dev(args) if args.dev else _run_serve(args)


if __name__ == "__main__":
    raise SystemExit(main())
