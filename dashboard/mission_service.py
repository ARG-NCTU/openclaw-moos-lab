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

import hashlib
import json
import math
import os
import re
import shutil
import uuid
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser().resolve()

MANAGED = ROOT / "missions/managed"
ACTIVE = ROOT / "config/active_mission.json"
DEFAULT = "s1_alpha_headless"
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]{2,47}$")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + "." + uuid.uuid4().hex + ".tmp"
    )
    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def digest(directory):
    h = hashlib.sha256()
    for name in [
        "alpha.moos",
        "alpha.bhv",
        "parameter_policy.json",
    ]:
        h.update(name.encode())
        h.update((directory / name).read_bytes())
    return h.hexdigest()[:12]


def selected():
    if ACTIVE.exists():
        return read(ACTIVE).get("mission_id", DEFAULT)
    return DEFAULT


def profile(identifier):
    if identifier == DEFAULT:
        return {
            "mission_id": DEFAULT,
            "label": "原始任務（保留既有結果）",
            "context": None,
            "template_dir": str(
                ROOT / "missions" / DEFAULT
            ),
        }

    if (
        not isinstance(identifier, str)
        or not IDENTIFIER.fullmatch(identifier)
    ):
        raise ValueError(
            "任務 ID 須為 3～48 個小寫字母、"
            "數字、底線或連字號，首字為英文字母"
        )

    directory = MANAGED / identifier
    item = read(directory / "mission.json")

    if (
        item.get("mission_id") != identifier
        or item.get("revision") != digest(directory)
    ):
        raise ValueError(
            "任務內容與版本不符，請從介面另建新任務"
        )

    if (
        (directory / "parameter_policy.json").read_bytes()
        != (ROOT / "config/parameter_policy.json").read_bytes()
    ):
        raise ValueError(
            "參數規則已變更，請重新建立任務版本"
        )

    return dict(
        item,
        template_dir=str(directory),
    )


def context_profile(context):
    if (
        not isinstance(context, str)
        or not re.fullmatch(
            r"[a-z][a-z0-9_-]{2,47}_[a-f0-9]{12}",
            context,
        )
    ):
        raise ValueError("任務結果識別碼無效")

    item = profile(context.rsplit("_", 1)[0])

    if item.get("context") != context:
        raise ValueError(
            "任務結果識別碼與版本不符"
        )

    return item


def coordinates(value, minimum):
    if not isinstance(value, str):
        raise ValueError("座標須為 x,y:x,y 格式")

    result = []

    for pair in value.strip().split(":"):
        parts = pair.strip().split(",")

        if len(parts) != 2:
            raise ValueError(
                "座標格式應為 x,y:x,y，"
                "例如 0,-20:80,-20:80,-80"
            )

        point = [float(v) for v in parts]

        if not all(
            math.isfinite(v) and abs(v) <= 10000
            for v in point
        ):
            raise ValueError(
                "目前任務介接器支援 "
                "-10000～10000 公尺的有限本地座標"
            )

        formatted = [
            (
                format(v, ".6f").rstrip("0").rstrip(".")
                if v else "0"
            )
            for v in point
        ]
        result.append(",".join(formatted))

    maximum = 1 if minimum == 1 else 100

    if not minimum <= len(result) <= maximum:
        raise ValueError(
            "返航點須為一點，任務航點須為 3～100 點"
        )

    return ":".join(result)


def replace_setting(text, name, field, value):
    blocks = list(re.finditer(
        r"(?ms)"
        r"^[ \t]*Behavior\s*=\s*[^\n{]+\s*\{\s*\n"
        r".*?^[ \t]*\}[ \t]*(?:\n|$)",
        text,
    ))

    chosen = [
        match
        for match in blocks
        if re.search(
            r"(?m)^\s*name\s*=\s*"
            + re.escape(name)
            + r"\s*$",
            match.group(),
        )
    ]

    if len(chosen) != 1:
        raise ValueError(
            "無法找到唯一行為：" + name
        )

    block = chosen[0]

    replacement, count = re.subn(
        r"(?m)^([ \t]*)"
        + re.escape(field)
        + r"[ \t]*=[^\n]*",
        lambda match: (
            match[1] + field + " = " + value
        ),
        block.group(),
    )

    if count != 1:
        raise ValueError(
            "任務設定不符此介接器：" + field
        )

    return (
        text[:block.start()]
        + replacement
        + text[block.end():]
    )


def route_values(text):
    values = []

    for behavior, field in [
        ("waypt_survey", "polygon"),
        ("waypt_return", "point"),
    ]:
        match = re.search(
            r"(?ms)^\s*name\s*=\s*"
            + behavior
            + r"\s*$(.*?)(?=^\s*\})",
            text,
        )

        setting = (
            re.search(
                r"(?m)^\s*"
                + field
                + r"\s*=\s*([^\n/]+)",
                match[1],
            )
            if match else None
        )

        values.append(
            setting[1].strip()
            if setting else ""
        )

    return values


def best(item):
    path = (
        ROOT / "registry/missions"
        / item["context"] / "best.json"
    )

    value = read(path) if path.exists() else {}
    candidate = value.get("candidate")

    if not isinstance(candidate, dict):
        return {
            "available": False,
            "status": "unavailable",
        }

    metrics = candidate.get("metrics") or {}

    return dict(
        candidate,
        available=True,
        status=value.get("status"),
        objective_mean=(
            metrics.get("objective_value") or {}
        ).get("mean"),
        mission_duration_mean=(
            metrics.get("mission_duration_s") or {}
        ).get("mean"),
    )


def baseline(router):
    identifier = selected()

    if identifier == DEFAULT:
        return None

    item = profile(identifier)
    policy = read(
        Path(item["template_dir"])
        / "parameter_policy.json"
    )

    parameters = {
        name: float(spec["default"])
        for name, spec in policy["parameters"].items()
    }

    incumbent = best(item)

    if (
        incumbent.get("status") == "confirmed"
        and isinstance(
            incumbent.get("parameters"), dict
        )
    ):
        parameters = incumbent["parameters"]

    validation = router.validate_parameter_values(
        parameters,
        baseline=parameters,
        require_all=True,
    )

    return {
        "source": (
            "mission_confirmed_best"
            if incumbent.get("status") == "confirmed"
            else "mission_policy_defaults"
        ),
        "status": incumbent.get("status", "fallback"),
        "parameters": validation["effective"],
        "parameter_signature": incumbent.get(
            "parameter_signature"
        ),
        "mission_id": identifier,
        "mission_context": item["context"],
        "candidate_names": incumbent.get(
            "candidate_names", []
        ),
    }


def attach(prepared, router):
    identifier = selected()

    if identifier == DEFAULT:
        return prepared

    item = profile(identifier)

    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in prepared["effective"].values()
    ):
        raise ValueError(
            "任務參數必須為有限數值"
        )

    metadata = {
        "mission_id": identifier,
        "mission_context": item["context"],
    }

    prepared["candidate"].update(metadata)
    prepared.update(metadata)

    router.write_json_atomic(
        Path(prepared["candidate_path"]),
        prepared["candidate"],
    )

    return prepared


def ensure_idle(router):
    experiment = router.run_experiment_service(
        ["status"]
    )

    if (
        not experiment.get("ok")
        or experiment.get("data", {}).get("active")
    ):
        raise ValueError(
            "實驗仍在執行，請完成或停止後再切換任務"
        )

    for command in [
        "guard-status",
        "autopilot-status",
    ]:
        response = router.run_moos_command(
            [str(router.MOOS_LAB), command]
        )
        data = response.get("data") or {}

        blocked = (
            not response.get("ok")
            or data.get("active")
        )

        if command == "guard-status":
            blocked = blocked or (
                not data.get("safe_to_recover")
                or any(
                    data.get("locks", {}).values()
                )
            )

        if blocked:
            raise ValueError(
                "系統仍在執行或狀態不明，"
                "暫時無法切換任務"
            )


def analyze_completed(router):
    response = router.run_experiment_service(
        ["status"]
    )

    data = response.get("data") or {}
    job = data.get("job") or {}
    result = job.get("result") or {}

    if (
        data.get("status") != "complete"
        or result.get("status") != "complete"
    ):
        raise ValueError(
            "請先讓單次或重複實驗正常完成，"
            "再分析本次結果"
        )

    identifier = selected()
    item = profile(identifier)
    directories = []

    if job.get("mode") == "single":
        directories = [
            Path(result["run_directory"]).resolve()
        ]

    elif job.get("mode") == "repeat":
        directories = [
            (
                ROOT / "runs" / row["run_id"]
            ).resolve()
            for row in result.get("runs", [])
            if row.get("successful")
            and row.get("run_id")
        ]

    if not directories:
        raise ValueError(
            "沒有可分析的完成紀錄"
        )

    for directory in directories:
        if (
            not directory.is_relative_to(ROOT / "runs")
            or read(
                directory / "state.json"
            ).get("mission_context")
            != item.get("context")
        ):
            raise ValueError(
                "完成紀錄與目前選擇的任務不同，"
                "請切回原任務"
            )

    if not re.fullmatch(
        r"[A-Za-z0-9_-]{8,80}",
        job.get("job_id", ""),
    ):
        raise ValueError(
            "實驗工作識別碼無效"
        )

    export = (
        ROOT / "runs/analysis_exports"
        / job["job_id"]
    )
    mapping = export / "dataset.json"

    import dataset_manager

    if mapping.exists():
        dataset = read(mapping)["dataset"]

    else:
        source = export / "source"

        for directory in directories:
            target = (
                source / "trials"
                / directory.name / "raw"
            )

            for path in directory.rglob("*"):
                if (
                    path.is_file()
                    and path.name.lower().endswith(
                        dataset_manager.SUFFIXES
                    )
                ):
                    destination = (
                        target
                        / path.relative_to(directory)
                    )
                    destination.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    shutil.copy2(path, destination)

        dataset = (
            "sim_"
            + hashlib.sha256(
                (
                    identifier + job["job_id"]
                ).encode()
            ).hexdigest()[:20]
        )

        dataset_manager.dispatch({
            "action": "create",
            "dataset": dataset,
            "label": (
                item["label"]
                + "｜" + job["job_id"]
            ),
            "source": str(source),
        })

        write(mapping, {"dataset": dataset})

    state = dataset_manager.status(dataset)

    if state["status"] not in {
        "queued", "running", "complete"
    }:
        state = dataset_manager.dispatch({
            "action": "start",
            "dataset": dataset,
            "active_var": "DEPLOY",
            "active_value": "true",
        })

    return dict(state, dataset_id=dataset)


def handle(request, router):
    action = request.get("action")
    identifier = selected()

    if action == "list_missions":
        rows = [profile(DEFAULT)]

        if MANAGED.exists():
            rows += [
                profile(path.name)
                for path in sorted(MANAGED.iterdir())
                if path.is_dir()
                and (path / "mission.json").is_file()
            ]

        return {
            "ok": True,
            "data": {
                "selected": identifier,
                "missions": rows,
            },
        }

    if action == "get_mission":
        item = profile(
            request.get("mission_id", identifier)
        )

        points, home = route_values(
            (
                Path(item["template_dir"])
                / "alpha.bhv"
            ).read_text(encoding="utf-8")
        )

        return {
            "ok": True,
            "data": dict(
                item,
                waypoints=points,
                return_point=home,
            ),
        }

    if action == "create_mission":
        name = request.get("mission_id")

        if (
            not isinstance(name, str)
            or not IDENTIFIER.fullmatch(name)
            or name == DEFAULT
        ):
            raise ValueError(
                "請使用新的任務 ID：3～48 個小寫字母、"
                "數字、底線或連字號"
            )

        label = request.get("label", name)

        if (
            not isinstance(label, str)
            or not 1 <= len(label) <= 80
        ):
            raise ValueError(
                "任務名稱須為 1～80 個字"
            )

        points = coordinates(
            request.get("waypoints"), 3
        )
        home = coordinates(
            request.get("return_point", "0,-20"),
            1,
        )

        source = ROOT / "missions" / DEFAULT
        text = (
            source / "alpha.bhv"
        ).read_text(encoding="utf-8")

        text = replace_setting(
            text,
            "waypt_survey",
            "polygon",
            points,
        )
        text = replace_setting(
            text,
            "waypt_return",
            "point",
            home,
        )

        directory = MANAGED / name
        directory.mkdir(
            parents=True,
            exist_ok=False,
        )

        try:
            shutil.copy2(
                source / "alpha.moos",
                directory / "alpha.moos",
            )
            shutil.copy2(
                ROOT / "config/parameter_policy.json",
                directory / "parameter_policy.json",
            )
            (directory / "alpha.bhv").write_text(
                text,
                encoding="utf-8",
            )

            revision = digest(directory)

            item = {
                "schema_version": 1,
                "mission_id": name,
                "label": label,
                "adapter": "alpha_waypoint_v1",
                "revision": revision,
                "context": name + "_" + revision,
            }

            write(
                directory / "mission.json",
                item,
            )

        except Exception:
            shutil.rmtree(directory)
            raise

        return {
            "ok": True,
            "data": profile(name),
        }

    if action == "select_mission":
        item = profile(
            request.get("mission_id")
        )
        ensure_idle(router)

        write(ACTIVE, {
            "schema_version": 1,
            "mission_id": item["mission_id"],
        })

        return {"ok": True, "data": item}

    if action == "analyze_experiment_logs":
        return {
            "ok": True,
            "data": analyze_completed(router),
        }

    if identifier == DEFAULT:
        return None

    relevant = (
        action in {"get_best", "get_status"}
        or (
            isinstance(action, str)
            and action.startswith(
                ("optimizer_", "autopilot_")
            )
        )
    )

    if not relevant:
        return None

    item = profile(identifier)

    if (
        isinstance(action, str)
        and action.startswith(
            ("optimizer_", "autopilot_")
        )
    ):
        if action == "autopilot_status":
            return {
                "ok": True,
                "result": {
                    "ok": True,
                    "data": {
                        "status":
                            "not_configured_for_mission",
                        "active": False,
                    },
                },
            }

        raise ValueError(
            "此階段自訂任務支援單次與重複實驗；"
            "自訂任務最佳化尚未接入。"
            "請切回原始任務使用既有最佳化功能"
        )

    if action == "get_best":
        return {
            "ok": True,
            "result": {
                "ok": True,
                "data": best(item),
            },
        }

    if action == "get_status":
        result = router.run_moos_command([
            str(router.MOOS_LAB),
            "status",
        ])

        if isinstance(result.get("data"), dict):
            result["data"]["best"] = best(item)
            result["data"]["optimizer"] = {
                "status":
                    "not_configured_for_mission",
            }
            result["data"]["mission_id"] = identifier

        return {
            "ok": result.get("ok", False),
            "result": result,
        }

    return None
