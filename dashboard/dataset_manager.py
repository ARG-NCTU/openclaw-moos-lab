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

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser().resolve()

STORE = ROOT / "imports/moos_logs"
JOBS = ROOT / "dashboard/logs/dataset_imports"
REGISTRY = ROOT / "config/log_datasets.json"

SCRIPTS = [
    "moos_log_analyzer_v1.py",
    "moos_log_quality_v1.py",
    "moos_avoidance_events_v1.py",
    "moos_contact_events_v1.py",
    "moos_log_report_v1.py",
]

SUFFIXES = (
    ".alog", "._moos", "._bhv", ".moos",
    ".bhv", ".blog", ".xlog", ".ylog",
)

ID = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + "." + uuid.uuid4().hex + ".tmp"
    )
    temporary.write_text(
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


@contextmanager
def lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def job(identifier):
    if (
        not isinstance(identifier, str)
        or not ID.fullmatch(identifier)
    ):
        raise ValueError(
            "資料集 ID 請用 3～64 個小寫英文字母、"
            "數字、底線或連字號，首字為英文字母"
        )
    return JOBS / identifier


def roots():
    candidates = [
        Path.home() / "Downloads",
        Path.home() / "Desktop",
        ROOT / "imports/moos_logs",
        ROOT / "runs",
    ]
    return [
        path.resolve()
        for path in candidates
        if path.is_dir()
    ]


def local_path(value):
    if not isinstance(value, str) or not value:
        raise ValueError("請選擇來源路徑")

    path = Path(value).expanduser().resolve(strict=True)

    if not any(path.is_relative_to(p) for p in roots()):
        raise ValueError(
            "請選擇下載、桌面、imports/moos_logs "
            "或 runs 內的日誌"
        )

    return path


def status(identifier):
    state = read(job(identifier) / "state.json")

    if (
        state["status"] in {"queued", "running"}
        and time.time() - state.get("updated_at", 0) > 30
    ):
        try:
            command = Path(
                f'/proc/{state.get("pid", 0)}/cmdline'
            ).read_bytes().split(b"\0")

            alive = (
                str(Path(__file__).resolve()).encode()
                in command
                and identifier.encode() in command
            )
        except OSError:
            alive = False

        if not alive:
            state = dict(
                state,
                status="failed",
                error=(
                    "分析程序已離線；已保留原始資料，"
                    "可重新分析"
                ),
            )

    return state


def safe_relative(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 1500
        or "\\" in value
        or "\x00" in value
    ):
        raise ValueError("檔名無效")

    parts = value.split("/")

    if any(
        part in {"", ".", ".."}
        or part.startswith(".")
        for part in parts
    ):
        raise ValueError(
            "不接受隱藏檔或相對跳躍路徑"
        )

    path = PurePosixPath(value)

    if (
        path.is_absolute()
        or not value.lower().endswith(SUFFIXES)
    ):
        raise ValueError(
            "僅接受 MOOS 日誌及設定檔"
        )

    return Path(*parts)


def dispatch(request):
    action = request.get("action")

    if action == "browse":
        if not request.get("path"):
            return {
                "path": "",
                "parent": "",
                "entries": [
                    {
                        "name": str(path),
                        "path": str(path),
                        "directory": True,
                    }
                    for path in roots()
                ],
            }

        path = local_path(request["path"])

        if not path.is_dir():
            raise ValueError("請選擇資料夾")

        entries = sorted(
            (
                item
                for item in path.iterdir()
                if not item.is_symlink()
                and not item.name.startswith(".")
                and (
                    item.is_dir()
                    or item.name.lower().endswith(SUFFIXES)
                )
            ),
            key=lambda item: (
                not item.is_dir(),
                item.name.lower(),
            ),
        )

        parent = (
            str(path.parent)
            if any(
                path.parent.is_relative_to(root)
                for root in roots()
            )
            else ""
        )

        return {
            "path": str(path),
            "parent": parent,
            "entries": [
                {
                    "name": item.name,
                    "path": str(item),
                    "directory": item.is_dir(),
                }
                for item in entries[:500]
            ],
            "truncated": len(entries) > 500,
        }

    if action == "create":
        identifier = request.get("dataset")
        folder = job(identifier)
        label = request.get("label") or identifier

        if (
            not isinstance(label, str)
            or len(label) > 120
        ):
            raise ValueError("名稱最多 120 個字")

        registered = (
            REGISTRY.is_file()
            and identifier
            in read(REGISTRY).get("datasets", {})
        )

        if (STORE / identifier).exists() or registered:
            raise ValueError(
                "資料集 ID 已存在，請換一個 ID"
            )

        source = (
            str(local_path(request["source"]))
            if request.get("source")
            else None
        )

        if (
            source
            and (STORE / identifier).is_relative_to(
                Path(source)
            )
        ):
            raise ValueError(
                "來源不可包含這次匯入目的地，"
                "請選更內層的日誌資料夾"
            )

        count = request.get("file_count")

        if (
            not source
            and (
                type(count) is not int
                or not 1 <= count <= 10000
            )
        ):
            raise ValueError(
                "瀏覽器匯入須提供 1～10000 份預期檔案"
            )

        folder.mkdir(parents=True, exist_ok=False)

        try:
            (STORE / identifier / "raw").mkdir(
                parents=True,
                exist_ok=False,
            )
        except Exception:
            folder.rmdir()
            raise

        state = {
            "dataset_id": identifier,
            "label": label,
            "status": "ready" if source else "uploading",
            "source": source,
            "file_count": count,
            "updated_at": time.time(),
            "stage": "等待開始",
            "error": None,
        }

        write(folder / "state.json", state)
        return state

    identifier = request.get("dataset")
    folder = job(identifier)

    if action == "status":
        return status(identifier)

    if action == "start":
        with lock(folder / "job.lock"):
            state = status(identifier)

            if state["status"] in {
                "queued", "running", "complete"
            }:
                raise ValueError(
                    "這個資料集正在分析或已完成，"
                    "請勿重複啟動"
                )

            variable = request.get(
                "active_var", "DEPLOY"
            )
            value = request.get(
                "active_value", "true"
            )

            if (
                not isinstance(variable, str)
                or not re.fullmatch(
                    r"[A-Za-z][A-Za-z0-9_]{0,79}",
                    variable,
                )
            ):
                raise ValueError(
                    "作業旗標變數名稱無效"
                )

            if (
                not isinstance(value, str)
                or not 1 <= len(value) <= 80
            ):
                raise ValueError(
                    "旗標值長度須為 1～80"
                )

            if not state["source"]:
                manifest_path = folder / "files.json"
                manifest = (
                    read(manifest_path)
                    if manifest_path.exists()
                    else {}
                )

                if (
                    len(manifest) != state["file_count"]
                    or not manifest
                    or not any(
                        name.endswith(".alog")
                        for name in manifest
                    )
                    or any(
                        not item["complete"]
                        for item in manifest.values()
                    )
                ):
                    raise ValueError(
                        "請先完整傳送日誌，"
                        "至少要有一份 .alog"
                    )

            missing = [
                name
                for name in SCRIPTS
                if not (ROOT / "bin" / name).is_file()
            ]

            if missing:
                raise ValueError(
                    "缺少分析器：" + ", ".join(missing)
                )

            with (JOBS / "analysis.lock").open(
                "a+"
            ) as admission:
                try:
                    fcntl.flock(
                        admission,
                        fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )
                except BlockingIOError:
                    raise ValueError(
                        "另一個資料集正在分析，"
                        "請完成後再開始"
                    )

                state.update(
                    status="queued",
                    stage="已排入分析",
                    active_var=variable,
                    active_value=value,
                    updated_at=time.time(),
                    error=None,
                )
                write(folder / "state.json", state)

                try:
                    with (folder / "worker.log").open(
                        "a"
                    ) as log:
                        subprocess.Popen(
                            [
                                sys.executable,
                                str(Path(__file__).resolve()),
                                "--worker",
                                identifier,
                                str(admission.fileno()),
                            ],
                            cwd=ROOT,
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=log,
                            start_new_session=True,
                            pass_fds=(admission.fileno(),),
                        )
                except Exception:
                    state.update(
                        status="failed",
                        error="無法啟動分析程序",
                    )
                    write(folder / "state.json", state)
                    raise

        return state

    raise ValueError("不支援的資料集操作")


def upload(handler):
    identifier = handler.headers.get("X-Dataset-ID")
    folder = job(identifier)

    relative = safe_relative(
        unquote(
            handler.headers.get("X-Log-Path", "")
        )
    )

    total = int(
        handler.headers.get("X-File-Size", "-1")
    )
    offset = int(
        handler.headers.get("X-File-Offset", "-1")
    )
    size = int(
        handler.headers.get("Content-Length", "-1")
    )

    if (
        not 0 <= total <= 2 * 1024**4
        or not 0 <= offset <= total
        or not 0 <= size <= 4 * 1024**2
        or offset + size > total
    ):
        raise ValueError(
            "檔案大小或分段位置無效"
        )

    with lock(folder / "job.lock"):
        state = read(folder / "state.json")

        if (
            state["status"] != "uploading"
            or state["source"]
        ):
            raise ValueError(
                "此資料集目前不接受檔案"
            )

        manifest_path = folder / "files.json"
        manifest = (
            read(manifest_path)
            if manifest_path.exists()
            else {}
        )

        name = relative.as_posix()

        if (
            name not in manifest
            and len(manifest) >= state["file_count"]
        ):
            raise ValueError(
                "超過原先選擇的檔案數量"
            )

        entry = manifest.get(
            name,
            {"size": total, "complete": False},
        )

        if (
            entry["size"] != total
            or entry["complete"]
        ):
            raise ValueError(
                "檔案已完成或大小不一致"
            )

        temporary = folder / (
            hashlib.sha256(name.encode()).hexdigest()
            + ".part"
        )

        current_size = (
            temporary.stat().st_size
            if temporary.exists()
            else 0
        )

        if current_size != offset:
            raise ValueError(
                "分段位置不符，請重新建立資料集匯入"
            )

        entry["complete"] = False
        manifest[name] = entry
        write(manifest_path, manifest)

        body = handler.rfile.read(size)

        if len(body) != size:
            raise ValueError(
                "檔案分段傳輸中斷"
            )

        with temporary.open("ab") as stream:
            stream.write(body)

        if offset + size == total:
            destination = (
                STORE / identifier / "raw" / relative
            )
            destination.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            if destination.exists():
                raise ValueError(
                    "目的檔案已存在"
                )

            temporary.replace(destination)
            entry["complete"] = True
            write(manifest_path, manifest)

    return {
        "received_bytes": offset + size,
        "complete": entry["complete"],
    }


def handle_http(handler):
    try:
        host = handler.headers.get("Host", "")
        parsed = urlsplit("http://" + host)

        if parsed.hostname not in {
            "127.0.0.1", "localhost", "::1"
        }:
            raise ValueError(
                "資料匯入只開放本機連線"
            )

        if (
            handler.headers.get("Origin")
            not in {None, "http://" + host}
            or handler.headers.get("Sec-Fetch-Site")
            == "cross-site"
        ):
            raise ValueError(
                "拒絕跨網站操作"
            )

        if (
            handler.headers.get("X-Moos-Workspace")
            != "1"
        ):
            raise ValueError(
                "缺少資料管理識別標頭"
            )

        handler.connection.settimeout(120)

        if (
            urlsplit(handler.path).path
            == "/api/log-chunk"
        ):
            data = upload(handler)
        else:
            length = int(
                handler.headers.get(
                    "Content-Length", "-1"
                )
            )

            if not 0 < length <= 65536:
                raise ValueError(
                    "請求長度無效"
                )

            request = json.loads(
                handler.rfile.read(length)
            )

            if not isinstance(request, dict):
                raise ValueError(
                    "請求必須是 JSON 物件"
                )

            data = dispatch(request)

        handler.send_json(
            200,
            {"ok": True, "data": data},
        )

    except (
        ValueError, OSError, KeyError, TypeError
    ) as exc:
        handler.close_connection = True
        handler.send_json(
            400,
            {"ok": False, "error": str(exc)},
        )


def worker(identifier, inherited_lock):
    folder = job(identifier)
    state = read(folder / "state.json")

    def update(stage, **extra):
        state.update(
            status="running",
            pid=os.getpid(),
            updated_at=time.time(),
            stage=stage,
            **extra,
        )
        write(folder / "state.json", state)
        print(stage, flush=True)

    def run(name, *args):
        print("執行：" + name, flush=True)
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "bin" / name),
                *map(str, args),
            ],
            cwd=ROOT,
            check=True,
        )

    try:
        update("1/6 匯入日誌")
        raw = STORE / identifier / "raw"

        if (
            state["source"]
            and not state.get("copied")
        ):
            source = local_path(state["source"])

            paths = (
                [source]
                if source.is_file()
                else sorted(
                    path
                    for path in source.rglob("*")
                    if path.is_file()
                    and not path.is_symlink()
                    and path.name.lower().endswith(
                        SUFFIXES
                    )
                    and not any(
                        part.startswith(".")
                        for part in path.relative_to(
                            source
                        ).parts
                    )
                )
            )

            if not any(
                path.suffix == ".alog"
                for path in paths
            ):
                raise ValueError(
                    "選擇的資料沒有 .alog"
                )

            for index, path in enumerate(paths, 1):
                local_path(str(path))

                relative = (
                    Path(path.name)
                    if source.is_file()
                    else path.relative_to(source)
                )

                destination = (
                    raw
                    / safe_relative(
                        relative.as_posix()
                    )
                )
                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                temporary = destination.with_name(
                    destination.name + ".copying"
                )

                before = path.stat()
                shutil.copy2(path, temporary)
                after = path.stat()

                if (
                    before.st_size,
                    before.st_mtime_ns,
                ) != (
                    after.st_size,
                    after.st_mtime_ns,
                ):
                    raise ValueError(
                        "來源日誌仍在變動，"
                        "請結束紀錄後再匯入："
                        + str(path)
                    )

                temporary.replace(destination)
                update(
                    f"1/6 匯入日誌 "
                    f"{index}/{len(paths)}"
                )

            state["copied"] = True

        output = (
            STORE / identifier / "derived"
            / ("analysis_" + uuid.uuid4().hex[:12])
        )
        output.mkdir(parents=True)

        batch_path = output / "batch_summary.json"

        update("2/6 分析導航與作業旗標")

        run(
            SCRIPTS[0],
            "--input", raw,
            "--output", output / "navigation",
            "--active-var", state["active_var"],
            "--active-value", state["active_value"],
            "--max-gap-seconds", "2",
            "--xy-tolerance-seconds", "0.01",
        )

        batch = read(
            output / "navigation/summary.json"
        )

        if (
            batch.get("status") != "complete"
            or not batch.get("logs")
        ):
            raise ValueError(
                "導航分析未完成"
            )

        for item in batch["logs"]:
            parts = Path(
                item["source_alog"]
            ).relative_to(raw).parts

            group = "imported_recording_group"

            if (
                "trials" in parts
                and parts.index("trials") + 1
                < len(parts) - 1
            ):
                group = parts[
                    parts.index("trials") + 1
                ]
            elif "unassigned" in parts:
                group = "unassigned"

            item["recording_group"] = group
            item["community"] = (
                item.get("moos_settings") or {}
            ).get("community") or "unknown"

        write(batch_path, batch)

        update("3/6 篩查日誌品質")

        run(
            SCRIPTS[1],
            "--batch-summary", batch_path,
            "--output", output / "quality_report.json",
        )

        update("4/6 分析行為模式事件")

        run(
            SCRIPTS[2],
            "--batch-summary", batch_path,
            "--output", output / "modes",
            "--inactive-modes", "none,complete",
        )

        run(
            SCRIPTS[3],
            "--input", output / "modes/summary.json",
            "--output", output / "contacts",
        )

        update("5/6 產生整合報告")

        run(
            SCRIPTS[4],
            "--batch-summary", batch_path,
            "--contact-summary",
            output / "contacts/summary.json",
            "--output", output / "report",
            "--activity-label",
            state["active_var"]
            + "="
            + state["active_value"],
        )

        report = output / "report/summary.json"

        if not read(report).get("logs"):
            raise ValueError(
                "整合報告沒有日誌"
            )

        update("6/6 登錄資料集")

        with lock(
            REGISTRY.with_suffix(".lock")
        ):
            registry = (
                read(REGISTRY)
                if REGISTRY.exists()
                else {
                    "schema_version": 1,
                    "datasets": {},
                }
            )

            if identifier in registry["datasets"]:
                raise ValueError(
                    "同名資料集已登錄，"
                    "不覆蓋既有資料"
                )

            registry["datasets"][identifier] = {
                "label": state["label"],
                "summary": str(
                    report.relative_to(ROOT)
                ),
            }

            write(REGISTRY, registry)

        state.update(
            status="complete",
            stage="分析完成，已加入統計區",
            report=str(report),
            log_count=len(batch["logs"]),
            error=None,
        )

    except Exception as exc:
        state.update(
            status="failed",
            stage="分析中止，來源資料保留",
            error=str(exc),
        )

        import traceback
        traceback.print_exc()

    finally:
        state["updated_at"] = time.time()
        write(folder / "state.json", state)
        os.close(inherited_lock)


if __name__ == "__main__":
    if (
        len(sys.argv) == 4
        and sys.argv[1] == "--worker"
    ):
        worker(
            sys.argv[2],
            int(sys.argv[3]),
        )
    else:
        print("此模組由 Dashboard 呼叫")
