#!/usr/bin/env python3

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path


LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser()

POLICY_PATH = (
    LAB_ROOT
    / "config"
    / "parameter_policy.json"
)

NUMBER_PATTERN = (
    r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
)

ASSIGNMENT_PATTERN = (
    r"(?:改成|設定為|設為|調整為|調成|變成|=|to)"
)

PARAMETER_ALIASES = {
    "survey_speed_alt": [
        "survey_speed_alt",
        "survey speed alt",
        "survey speed",
        "巡航速度",
        "測線速度",
        "survey速度",
    ],
    "survey_lead": [
        "survey_lead",
        "survey lead",
        "lead distance",
        "前視距離",
        "前導距離",
    ],
    "survey_lead_damper": [
        "survey_lead_damper",
        "survey lead damper",
        "lead damper",
        "前視阻尼",
        "前導阻尼",
    ],
    "survey_capture_radius": [
        "survey_capture_radius",
        "capture radius",
        "捕獲半徑",
        "到點半徑",
    ],
    "survey_slip_radius": [
        "survey_slip_radius",
        "slip radius",
        "滑移半徑",
        "容許偏移半徑",
    ],
    "return_speed": [
        "return_speed",
        "return speed",
        "回程速度",
        "返航速度",
    ],
}

SUSPICIOUS_PATTERNS = [
    r"\bsudo\b",
    r"\brm\s+-",
    r"\bchmod\b",
    r"\bchown\b",
    r"\bcurl\b",
    r"\bwget\b",
    r"\bpython\d*\s",
    r"\bbash\b",
    r"\bsh\s+-",
    r"/home/",
    r"\.\./",
    r"~/",
    r"&&",
    r"\|\|",
    r"\$\(",
    r"`",
    r">",
    r"<",
]


def normalize_text(value):
    if not isinstance(value, str):
        raise ValueError("command 必須是字串")

    normalized = unicodedata.normalize(
        "NFKC",
        value,
    )

    normalized = normalized.strip().lower()

    normalized = re.sub(
        r"\s+",
        " ",
        normalized,
    )

    if not normalized:
        raise ValueError("command 不可為空")

    if len(normalized) > 500:
        raise ValueError(
            "command 長度不可超過 500 字元"
        )

    return normalized


def load_policy():
    try:
        policy = json.loads(
            POLICY_PATH.read_text(
                encoding="utf-8"
            )
        )
    except FileNotFoundError as exc:
        raise ValueError(
            f"找不到參數 policy：{POLICY_PATH}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            "parameter_policy.json 格式錯誤"
        ) from exc

    parameters = policy.get("parameters")

    if not isinstance(parameters, dict):
        raise ValueError(
            "parameter policy 缺少 parameters"
        )

    return parameters


def check_suspicious_text(text):
    for pattern in SUSPICIOUS_PATTERNS:
        if re.search(pattern, text):
            raise ValueError(
                "指令包含不允許的 Shell、路徑"
                "或重導向內容"
            )


def contains_any(text, values):
    return any(
        value in text
        for value in values
    )


def extract_parameters(text):
    results = {}

    for name, aliases in PARAMETER_ALIASES.items():
        alias_pattern = "|".join(
            re.escape(alias)
            for alias in sorted(
                aliases,
                key=len,
                reverse=True,
            )
        )

        pattern = (
            rf"(?:{alias_pattern})"
            rf"\s*{ASSIGNMENT_PATTERN}\s*"
            rf"({NUMBER_PATTERN})"
        )

        match = re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )

        if match:
            results[name] = float(
                match.group(1)
            )

    return results


def validate_parameters(parameters):
    specifications = load_policy()

    for name, value in parameters.items():
        specification = specifications[name]

        minimum = float(
            specification["minimum"]
        )
        maximum = float(
            specification["maximum"]
        )

        if value < minimum or value > maximum:
            raise ValueError(
                f"{name} 必須介於 "
                f"{minimum} 和 {maximum}"
            )

    capture = parameters.get(
        "survey_capture_radius"
    )
    slip = parameters.get(
        "survey_slip_radius"
    )

    if (
        capture is not None
        and slip is not None
        and slip < capture
    ):
        raise ValueError(
            "survey_slip_radius 不可小於 "
            "survey_capture_radius"
        )


def extract_integer(
    text,
    aliases,
    minimum,
    maximum,
):
    alias_pattern = "|".join(
        re.escape(alias)
        for alias in sorted(
            aliases,
            key=len,
            reverse=True,
        )
    )

    pattern = (
        rf"(?:{alias_pattern})"
        r"\s*(?:設定為|設為|改成|調成|"
        r"=|為|是)?\s*(\d+)"
    )

    match = re.search(
        pattern,
        text,
        flags=re.IGNORECASE,
    )

    if not match:
        return None

    value = int(match.group(1))

    if value < minimum or value > maximum:
        raise ValueError(
            f"{aliases[0]} 必須介於 "
            f"{minimum} 和 {maximum}"
        )

    return value


def extract_repeat_count(text):
    patterns = [
        r"重複(?:實驗|任務)?\s*(\d+)\s*次",
        r"跑\s*(\d+)\s*次(?:實驗|任務)?",
        r"執行\s*(\d+)\s*次(?:實驗|任務)?",
    ]

    for pattern in patterns:
        match = re.search(pattern, text)

        if match:
            value = int(match.group(1))

            if value < 1 or value > 20:
                raise ValueError(
                    "重複次數必須介於 1 和 20"
                )

            return value

    return None


def clarification(
    original,
    normalized,
    message,
):
    return {
        "schema_version": 1,
        "ok": True,
        "command": original,
        "normalized_command": normalized,
        "action_request": None,
        "confidence": "none",
        "risk": "none",
        "requires_confirmation": False,
        "needs_clarification": True,
        "message": message,
    }


def parsed_action(
    original,
    normalized,
    action_request,
    message,
    risk="controlled",
):
    read_only = {
        "get_status",
        "get_best",
        "get_current_parameters",
        "experiment_status",
        "autopilot_status",
    }

    action = action_request["action"]

    return {
        "schema_version": 1,
        "ok": True,
        "command": original,
        "normalized_command": normalized,
        "action_request": action_request,
        "confidence": "high",
        "risk": (
            "read_only"
            if action in read_only
            else risk
        ),
        "requires_confirmation": (
            action not in read_only
        ),
        "needs_clarification": False,
        "message": message,
    }


def _parse_command_before_log_queries(command):
    original = command
    text = normalize_text(command)

    check_suspicious_text(text)

    parameters = extract_parameters(text)
    validate_parameters(parameters)

    has_start = contains_any(
        text,
        [
            "開始",
            "啟動",
            "執行",
            "跑一次",
            "start",
            "resume",
            "繼續",
        ],
    )

    has_stop = contains_any(
        text,
        [
            "停止",
            "停下",
            "終止",
            "stop",
        ],
    )

    has_pause = contains_any(
        text,
        [
            "暫停",
            "pause",
        ],
    )

    if has_start and has_stop:
        return clarification(
            original,
            text,
            "指令同時包含開始與停止，"
            "請分成兩個指令",
        )

    if contains_any(
        text,
        [
            "緊急停止",
            "emergency stop",
            "emergency_stop",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action": "emergency_stop",
            },
            "辨識為 Emergency Stop；"
            "執行時仍需輸入確認文字",
            risk="critical",
        )

    if contains_any(
        text,
        [
            "安全復原",
            "系統復原",
            "清理殘留程序",
            "recover",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action": "recover",
            },
            "辨識為安全復原",
        )

    autopilot_words = [
        "autopilot",
        "auto pilot",
        "全自動實驗",
        "全自動找最佳",
        "自動找最佳參數",
    ]

    if contains_any(
        text,
        autopilot_words,
    ):
        max_cycles = extract_integer(
            text,
            [
                "max cycles",
                "max_cycles",
                "最多循環",
                "循環次數",
            ],
            1,
            10,
        )

        if has_stop:
            action = "autopilot_stop"
        elif has_pause:
            action = "autopilot_pause"
        elif contains_any(
            text,
            ["繼續", "resume"],
        ):
            action = "autopilot_resume"
        elif has_start:
            action = "autopilot_start"
        else:
            return clarification(
                original,
                text,
                "請說明要啟動、暫停、"
                "繼續或停止 Autopilot",
            )

        request = {
            "action": action,
        }

        if (
            action == "autopilot_start"
            and max_cycles is not None
        ):
            request["max_cycles"] = (
                max_cycles
            )

        return parsed_action(
            original,
            text,
            request,
            f"辨識為 {action}",
        )

    optimizer_words = [
        "optimizer",
        "最佳化",
        "參數優化",
        "自動最佳化",
    ]

    if contains_any(
        text,
        optimizer_words,
    ):
        max_candidates = extract_integer(
            text,
            [
                "max candidates",
                "max_candidates",
                "最多候選",
                "候選參數",
            ],
            1,
            50,
        )

        warp = extract_integer(
            text,
            [
                "time warp",
                "warp",
                "時間倍率",
            ],
            1,
            100,
        )

        timeout = extract_integer(
            text,
            [
                "timeout",
                "逾時",
                "超時",
            ],
            10,
            3600,
        )

        if has_stop:
            action = "optimizer_stop"
        elif has_pause:
            action = "optimizer_pause"
        elif contains_any(
            text,
            ["繼續", "resume"],
        ):
            action = "optimizer_resume"
        elif has_start:
            action = "optimizer_start"
        else:
            return clarification(
                original,
                text,
                "請說明要開始、暫停、"
                "繼續或停止 Optimizer",
            )

        request = {
            "action": action,
        }

        if action in {
            "optimizer_start",
            "optimizer_resume",
        }:
            if max_candidates is not None:
                request["max_candidates"] = (
                    max_candidates
                )

            if warp is not None:
                request["warp"] = warp

            if timeout is not None:
                request["timeout"] = timeout

        return parsed_action(
            original,
            text,
            request,
            f"辨識為 {action}",
        )

    repeat_count = extract_repeat_count(
        text
    )

    experiment_words = [
        "實驗",
        "任務",
        "experiment",
    ]

    has_experiment_word = contains_any(
        text,
        experiment_words,
    )

    if (
        repeat_count is not None
        or (
            "重複" in text
            and has_experiment_word
        )
    ):
        if repeat_count is None:
            return clarification(
                original,
                text,
                "請說明要重複幾次，"
                "例如：重複實驗 3 次",
            )

        request = {
            "action": "repeat_start",
            "repeats": repeat_count,
        }

        if parameters:
            request["parameters"] = (
                parameters
            )

        warp = extract_integer(
            text,
            [
                "time warp",
                "warp",
                "時間倍率",
            ],
            1,
            100,
        )

        timeout = extract_integer(
            text,
            [
                "timeout",
                "逾時",
                "超時",
            ],
            30,
            3600,
        )

        if warp is not None:
            request["warp"] = warp

        if timeout is not None:
            request["timeout"] = timeout

        return parsed_action(
            original,
            text,
            request,
            (
                "辨識為重複實驗 "
                f"{repeat_count} 次"
            ),
        )

    if has_stop and has_experiment_word:
        return parsed_action(
            original,
            text,
            {
                "action": "experiment_stop",
            },
            "辨識為停止目前實驗",
        )

    if has_start and has_experiment_word:
        request = {
            "action": "experiment_start",
        }

        if parameters:
            request["parameters"] = (
                parameters
            )

        warp = extract_integer(
            text,
            [
                "time warp",
                "warp",
                "時間倍率",
            ],
            1,
            100,
        )

        timeout = extract_integer(
            text,
            [
                "timeout",
                "逾時",
                "超時",
            ],
            30,
            3600,
        )

        if warp is not None:
            request["warp"] = warp

        if timeout is not None:
            request["timeout"] = timeout

        return parsed_action(
            original,
            text,
            request,
            "辨識為開始單次實驗",
        )

    if parameters:
        return parsed_action(
            original,
            text,
            {
                "action": "prepare_parameters",
                "parameters": parameters,
            },
            "辨識為修改並準備參數",
        )

    if contains_any(
        text,
        [
            "查看目前參數",
            "查看參數",
            "目前參數",
            "參數是多少",
            "current parameters",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action":
                    "get_current_parameters",
            },
            "辨識為查看目前參數",
        )

    if contains_any(
        text,
        [
            "最佳結果",
            "最佳參數",
            "目前最佳",
            "查看 best",
            "get best",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action": "get_best",
            },
            "辨識為查看最佳結果",
        )

    if contains_any(
        text,
        [
            "實驗狀態",
            "任務狀態",
            "experiment status",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action": "experiment_status",
            },
            "辨識為查看實驗狀態",
        )

    if contains_any(
        text,
        [
            "查看狀態",
            "系統狀態",
            "目前狀態",
            "status",
        ],
    ):
        return parsed_action(
            original,
            text,
            {
                "action": "get_status",
            },
            "辨識為查看系統狀態",
        )

    if contains_any(
        text,
        [
            "return",
            "返航",
            "回航",
            "返回起點",
        ],
    ):
        return clarification(
            original,
            text,
            "Return 即時控制尚未接入 "
            "Action Router",
        )

    return clarification(
        original,
        text,
        "無法安全判斷你的意圖；"
        "請明確說明查看、修改、開始、"
        "停止、最佳化或 Autopilot",
    )


# LOG_NL_WRAPPER_V1
def parse_command(command):
    # MISSION_NL_V1
    from mission_natural_language import parse_mission_command
    mission_result = parse_mission_command(command)
    if mission_result is not None:
        return mission_result
    from log_natural_language import parse_log_command

    result = parse_log_command(command)
    if result is not None:
        return result

    return _parse_command_before_log_queries(command)


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Parse natural language into "
            "a safe MOOS Lab action"
        )
    )

    parser.add_argument(
        "command",
        help="Natural-language command",
    )

    args = parser.parse_args()

    try:
        result = parse_command(
            args.command
        )
    except ValueError as exc:
        result = {
            "schema_version": 1,
            "ok": False,
            "command": args.command,
            "action_request": None,
            "needs_clarification": False,
            "requires_confirmation": False,
            "error": str(exc),
        }

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
