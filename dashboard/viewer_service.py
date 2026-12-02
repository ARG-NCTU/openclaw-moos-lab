#!/usr/bin/env python3


# MOOS_RUNTIME_ENV_V1
import sys as _moos_env_sys
from pathlib import Path as _MoosEnvPath
_moos_env_root = _MoosEnvPath(__file__).resolve().parents[1]
if str(_moos_env_root / 'dashboard') not in _moos_env_sys.path:
    _moos_env_sys.path.insert(0, str(_moos_env_root / 'dashboard'))
from moos_runtime_env import configure_runtime_environment as _configure_moos_env
_configure_moos_env(_moos_env_root)
# END_MOOS_RUNTIME_ENV_V1

import argparse
import contextlib
import fcntl
import hashlib
import re
import datetime as dt
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path
from viewer_interactive import REVISION as VIEWER_REVISION, prepare_web_root, runtime_status


LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser()

DASHBOARD_DIR = LAB_ROOT / "dashboard"
LOG_DIR = DASHBOARD_DIR / "logs" / "viewer"
STATE_PATH = LOG_DIR / "state.json"

MISSION_DIR = (
    LAB_ROOT / "missions" / "s1_alpha_headless"
)
MISSION_FILE = MISSION_DIR / "alpha.moos"

DISPLAY_NAME = ":99"
VNC_PORT = 5901
WEB_PORT = 6080

NOVNC_ROOT = Path(os.environ.get("OPENCLAW_MOOS_NOVNC_ROOT", "/usr/share/novnc"))

PMARINEVIEWER = (
    shutil.which("pMarineViewer")
    or str(Path.home() / "moos-ivp/bin/pMarineViewer")
)
XVFB = shutil.which("Xvfb")
X11VNC = shutil.which("x11vnc")
WEBSOCKIFY = shutil.which("websockify")


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


def save_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(
            document,
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_state():
    try:
        value = json.loads(
            STATE_PATH.read_text(encoding="utf-8")
        )
    except (FileNotFoundError, json.JSONDecodeError):
        return None

    return value if isinstance(value, dict) else None


def process_alive(record):
    if not isinstance(record, dict):
        return False

    pid = record.get("pid")
    marker = record.get("marker")

    if not isinstance(pid, int) or pid < 2:
        return False

    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False

    command_path = Path(f"/proc/{pid}/cmdline")

    try:
        command = command_path.read_bytes().replace(
            b"\0",
            b" ",
        ).decode("utf-8", errors="replace")
    except OSError:
        return False

    return isinstance(marker, str) and marker in command


def port_is_open(port):
    with socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM,
    ) as connection:
        connection.settimeout(0.3)

        return (
            connection.connect_ex(
                ("127.0.0.1", port)
            )
            == 0
        )


def wait_for_port(port, timeout):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if port_is_open(port):
            return True

        time.sleep(0.2)

    return False


def viewer_url():
    return f"http://127.0.0.1:{WEB_PORT}/moos-viewer.html?view_only=true"


def get_status():
    state = load_state()

    if not state:
        return {
            "ok": True,
            "schema_version": 1,
            "status": "idle",
            "active": False,
            "any_active": False,
            "url": viewer_url(),
            "processes": {},
            **runtime_status(None, {}, {}, WEB_PORT),
        }

    processes = state.get("processes", {})
    process_status = {}

    for name, record in processes.items():
        process_status[name] = {
            "pid": record.get("pid"),
            "active": process_alive(record),
            "log": record.get("log"),
        }

    active_values = [
        item["active"]
        for item in process_status.values()
    ]

    all_active = (
        len(active_values) == 4
        and all(active_values)
    )
    any_active = any(active_values)

    if all_active and port_is_open(WEB_PORT):
        status_name = "running"
    elif any_active:
        status_name = "degraded"
    else:
        status_name = state.get("status", "stopped")

        if status_name == "running":
            status_name = "stopped"

    result = {
        "ok": True,
        "schema_version": 1,
        "status": status_name,
        "active": all_active,
        "any_active": any_active,
        "started_at": state.get("started_at"),
        "ended_at": state.get("ended_at"),
        "display": DISPLAY_NAME,
        "vnc_port": VNC_PORT,
        "web_port": WEB_PORT,
        "url": viewer_url(),
        "view_only": True,
        "mission_source": state.get("mission_source"),
        "moos_port": state.get("moos_port"),
        "warp": state.get("warp"),
        "community": state.get("community"),
        "processes": process_status,
    }
    result.update(runtime_status(state, processes, process_status, WEB_PORT))
    return result


def require_components():
    components = {
        "pMarineViewer": PMARINEVIEWER,
        "Xvfb": XVFB,
        "x11vnc": X11VNC,
        "websockify": WEBSOCKIFY,
    }

    missing = [
        name
        for name, path in components.items()
        if not path or not Path(path).is_file()
    ]

    if missing:
        raise ValueError(
            "缺少必要元件：" + ", ".join(missing)
        )

    if not MISSION_FILE.is_file():
        raise ValueError(
            f"找不到 mission：{MISSION_FILE}"
        )

    if not (NOVNC_ROOT / "vnc.html").is_file():
        raise ValueError(
            f"找不到 noVNC：{NOVNC_ROOT / 'vnc.html'}"
        )


def spawn_process(name, command, marker, env=None):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{name}.log"

    log_stream = log_path.open(
        "ab",
        buffering=0,
    )

    try:
        process = subprocess.Popen(
            command,
            cwd=MISSION_DIR,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        log_stream.close()

    return {
        "pid": process.pid,
        "marker": marker,
        "command": command,
        "log": str(log_path),
    }


def stop_processes(processes):
    records = list(processes.values())

    for record in reversed(records):
        if not process_alive(record):
            continue

        pid = record["pid"]

        try:
            group_id = os.getpgid(pid)
            os.killpg(group_id, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass

    deadline = time.monotonic() + 4

    while time.monotonic() < deadline:
        if not any(process_alive(item) for item in records):
            return

        time.sleep(0.2)

    for record in reversed(records):
        if not process_alive(record):
            continue

        pid = record["pid"]

        try:
            group_id = os.getpgid(pid)
            os.killpg(group_id, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


# FLEET_VIEWER_V1
@contextlib.contextmanager
def viewer_lock():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with (LOG_DIR / "viewer_service.lock").open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def prepare_viewer_mission(mission_file=None):
    if mission_file is None:
        import fleet_service
        active_fleet = fleet_service.status()
        prior = (load_state() or {}).get("mission_source")
        if active_fleet.get("active"):
            mission_file = active_fleet["job"]["shoreside_mission"]
        elif isinstance(prior, str) and Path(prior).is_file():
            mission_file = prior
    source = Path(mission_file or MISSION_FILE).expanduser().resolve()
    roots = [LAB_ROOT / "missions", LAB_ROOT / "runs"]
    if not source.is_file() or not any(source.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("Viewer mission 必須是本實驗室 missions/ 或 runs/ 內的檔案")
    content = source.read_text(encoding="utf-8")
    def value(key):
        match = re.search(rf"(?im)^\s*{key}\s*=\s*([^\s/]+)", content)
        if not match:
            raise ValueError("Viewer mission 缺少 " + key)
        return match[1]
    if value("ServerHost") not in {"localhost", "127.0.0.1"}:
        raise ValueError("此版本僅支援本機模擬 Viewer")
    import fleet_service
    fleet = fleet_service.status()
    if fleet.get("active") and source != Path(fleet["job"]["shoreside_mission"]).resolve():
        raise ValueError("多船任務執行中，Viewer 必須連接該任務岸端")
    return {"source": str(source), "content": content,
            "sha256": hashlib.sha256(content.encode()).hexdigest(),
            "moos_port": int(value("ServerPort")), "warp": float(value("MOOSTimeWarp")),
            "community": value("Community")}


def start_viewer(mission_file=None):
    with viewer_lock():
        return _start_viewer_unlocked(mission_file)


def stop_viewer():
    with viewer_lock():
        return _stop_viewer_unlocked()


def _start_viewer_unlocked(mission_file=None):
    require_components()
    selected = prepare_viewer_mission(mission_file)
    existing = get_status()
    previous = load_state() or {}
    if (existing["active"] and previous.get("mission_sha256") == selected["sha256"]
            and existing.get("interactive_supported")):
        previous["mission_source"] = selected["source"]
        save_json(STATE_PATH, previous)
        existing = get_status()
        existing["status"] = "already_running"
        return existing
    if existing["any_active"]:
        _stop_viewer_unlocked()
        existing = get_status()
    active_mission = LOG_DIR / "active_mission.moos"
    active_mission.write_text(selected["content"], encoding="utf-8")

    if existing["any_active"]:
        raise ValueError(
            "Viewer 處於不完整狀態，請先執行 stop"
        )

    if port_is_open(VNC_PORT):
        raise ValueError(
            f"VNC port {VNC_PORT} 已被使用"
        )

    if port_is_open(WEB_PORT):
        raise ValueError(
            f"Web port {WEB_PORT} 已被使用"
        )

    web_root = prepare_web_root(LAB_ROOT, NOVNC_ROOT)
    environment = os.environ.copy()
    environment["DISPLAY"] = DISPLAY_NAME

    processes = {}

    try:
        processes["xvfb"] = spawn_process(
            "xvfb",
            [
                XVFB,
                DISPLAY_NAME,
                "-screen",
                "0",
                "1280x800x24",
                "-nolisten",
                "tcp",
                "-ac",
            ],
            "Xvfb",
        )

        time.sleep(0.8)

        if not process_alive(processes["xvfb"]):
            raise ValueError(
                "Xvfb 啟動失敗，請查看 xvfb.log"
            )

        processes["viewer"] = spawn_process(
            "pmarineviewer",
            [
                PMARINEVIEWER,
                str(active_mission),
            ],
            "pMarineViewer",
            env=environment,
        )

        processes["x11vnc"] = spawn_process(
            "x11vnc",
            [
                X11VNC,
                "-display",
                DISPLAY_NAME,
                "-localhost",
                "-forever",
                "-shared",
                "-nopw",
                "-noxdamage",
                "-rfbport",
                str(VNC_PORT),
            ],
            "x11vnc",
        )

        if not wait_for_port(VNC_PORT, 6):
            raise ValueError(
                "x11vnc 啟動失敗，請查看 x11vnc.log"
            )

        processes["websockify"] = spawn_process(
            "websockify",
            [
                WEBSOCKIFY,
                f"--web={web_root}",
                f"127.0.0.1:{WEB_PORT}",
                f"127.0.0.1:{VNC_PORT}",
            ],
            "websockify",
        )

        if not wait_for_port(WEB_PORT, 6):
            raise ValueError(
                "websockify 啟動失敗，"
                "請查看 websockify.log"
            )

        time.sleep(0.5)

        failed = [
            name
            for name, record in processes.items()
            if not process_alive(record)
        ]

        if failed:
            raise ValueError(
                "以下程序啟動失敗："
                + ", ".join(failed)
            )

    except Exception:
        stop_processes(processes)
        raise

    state = {
        "schema_version": 1,
        "status": "running",
        "started_at": now(),
        "ended_at": None,
        "display": DISPLAY_NAME,
        "vnc_port": VNC_PORT,
        "web_port": WEB_PORT,
        "url": viewer_url(),
        "view_only": False,
        "viewer_revision": VIEWER_REVISION,
        "default_view_only": True,
        "processes": processes,
    }

    state.update(mission_source=selected["source"], mission_sha256=selected["sha256"],
                 moos_port=selected["moos_port"], warp=selected["warp"], community=selected["community"])
    save_json(STATE_PATH, state)
    return get_status()


def _stop_viewer_unlocked():
    state = load_state()

    if not state:
        return {
            "ok": True,
            "schema_version": 1,
            "status": "already_stopped",
            "active": False,
        }

    stop_processes(state.get("processes", {}))

    state["status"] = "stopped"
    state["ended_at"] = now()
    save_json(STATE_PATH, state)

    result = get_status()
    result["status"] = "stopped"
    return result


def main():
    parser = argparse.ArgumentParser(
        description="MOOS pMarineViewer web streaming service"
    )
    parser.add_argument(
        "action",
        choices=("status", "start", "stop"),
    )
    parser.add_argument("--mission", type=Path)
    args = parser.parse_args()

    try:
        if args.action == "status":
            result = get_status()
        elif args.action == "start":
            result = start_viewer(args.mission)
        else:
            result = stop_viewer()

        exit_code = 0

    except (ValueError, OSError) as exc:
        result = {
            "ok": False,
            "schema_version": 1,
            "status": "error",
            "error": str(exc),
        }
        exit_code = 1

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
