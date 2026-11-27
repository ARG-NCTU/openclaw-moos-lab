import re
import unicodedata


def parse_mission_command(command):
    if not isinstance(command, str):
        return None

    text = unicodedata.normalize(
        "NFKC", command
    ).strip()

    request = None

    if text in {
        "列出任務",
        "列出模擬任務",
        "查看任務列表",
    }:
        request = {"action": "list_missions"}

    elif text in {
        "查看目前任務", "目前任務"
    }:
        request = {"action": "get_mission"}

    elif text == "分析本次實驗結果":
        request = {
            "action": "analyze_experiment_logs"
        }

    else:
        match = re.fullmatch(
            r"切換任務\s+"
            r"([a-z][a-z0-9_-]{2,47})",
            text,
        )

        if match:
            request = {
                "action": "select_mission",
                "mission_id": match[1],
            }

        else:
            match = re.fullmatch(
                r"建立任務\s+"
                r"([a-z][a-z0-9_-]{2,47})"
                r"\s*[,;]\s*航點\s+(.+?)"
                r"\s*[,;]\s*返航點\s+([^:]+)",
                text,
            )

            if match:
                request = {
                    "action": "create_mission",
                    "mission_id": match[1],
                    "waypoints": match[2].strip(),
                    "return_point": match[3].strip(),
                }

    if (
        request is None
        and not text.startswith(
            ("切換任務", "建立任務")
        )
    ):
        return None

    readonly = bool(
        request
        and request["action"] in {
            "list_missions", "get_mission"
        }
    )

    return {
        "schema_version": 1,
        "ok": True,
        "command": command,
        "normalized_command": text,
        "action_request": request,
        "confidence": "high" if request else "none",
        "risk": (
            "read_only"
            if readonly
            else "controlled" if request else "none"
        ),
        "requires_confirmation": bool(
            request and not readonly
        ),
        "needs_clarification": request is None,
        "message": (
            "辨識為任務設定操作；"
            "切換後的單次與重複實驗使用目前任務"
            if request
            else (
                "請指定任務 ID；建立時請用"
                "「建立任務 demo_task,"
                "航點 0,-20:80,-20:80,-80,"
                "返航點 0,-20」"
            )
        ),
    }
