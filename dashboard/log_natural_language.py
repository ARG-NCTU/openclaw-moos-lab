#!/usr/bin/env python3
import re
import unicodedata


def parse_log_command(command):
    if not isinstance(command, str):
        return None

    text = unicodedata.normalize("NFKC", command).strip().lower()
    text = re.sub(r"\s+", " ", text).rstrip("。.!！?？")

    if not re.search(
        r"日誌|歷史紀錄|模式事件|(?<![a-z0-9_])logs?(?:\b|_)",
        text,
    ):
        return None

    base = dict(
        schema_version=1,
        ok=True,
        command=command,
        normalized_command=text,
        action_request=None,
        confidence="none",
        risk="none",
        requires_confirmation=False,
        needs_clarification=True,
        message=(
            "請使用明確的日誌查詢，例如：查看日誌摘要、"
            "查看 js1 日誌品質、查看 js1 對 js2 的模式事件。"
        ),
    )

    if len(text) > 2000:
        base["message"] = "日誌查詢過長，請縮短至 2000 字元內。"
        return base

    body = re.sub(
        r"^(?:請幫我|麻煩幫我|幫我|請你|麻煩|請)\s*",
        "",
        text,
    )
    body = re.sub(r"\s*一下$", "", body)

    if re.fullmatch(
        r"(?:列出|查看|查詢|顯示)\s*(?:所有|全部)?\s*日誌資料集",
        body,
    ):
        request = {"action": "get_log_datasets"}
        message = "辨識為列出日誌資料集"

    else:
        match = re.match(r"^(?:查看|查詢|顯示)\s*", body)
        if not match:
            return base

        body = body[match.end():]
        request = {}

        dataset = re.match(
            r"^(?:資料集\s+([a-z0-9_-]+)|(logs_[a-z0-9_-]+))\s*",
            body,
        )
        if dataset:
            request["dataset"] = dataset.group(1) or dataset.group(2)
            body = body[dataset.end():]

        group = re.search(
            r"\s*(?:紀錄組\s*)?(exp_[0-9]{8}_[0-9]{4})$",
            body,
        )
        if group:
            request["recording_group"] = group.group(1)
            body = body[:group.start()].strip()

        pair = re.fullmatch(
            r"([a-z][a-z0-9_-]*)\s*對\s*"
            r"([a-z][a-z0-9_-]*)\s*的?\s*"
            r"(?:日誌)?(?:模式事件|避碰模式事件)",
            body,
        )
        own = re.fullmatch(
            r"([a-z][a-z0-9_-]*)\s*的?\s*"
            r"(日誌摘要|日誌分析(?:結果)?|"
            r"日誌品質(?:問題|報告)?|日誌模式事件)",
            body,
        )

        if pair:
            request.update(
                action="get_log_contacts",
                community=pair.group(1),
                contact=pair.group(2),
            )

        else:
            if own:
                request["community"] = own.group(1)
                body = own.group(2)

            if re.fullmatch(
                r"(?:歷史)?日誌(?:摘要|分析(?:結果)?|統計|報告)",
                body,
            ):
                request["action"] = "get_log_summary"

            elif re.fullmatch(
                r"(?:歷史)?日誌(?:品質(?:問題|報告)?|異常)",
                body,
            ):
                request["action"] = "get_log_quality"

            elif re.fullmatch(
                r"(?:歷史)?日誌(?:模式事件|避碰模式事件)",
                body,
            ):
                request["action"] = "get_log_contacts"

            else:
                return base

        message = (
            "辨識為唯讀日誌查詢；資料中的模式區間"
            "與實際遭遇／避碰動作會分開呈現。"
        )

    base.update(
        action_request=request,
        confidence="high",
        risk="read_only",
        requires_confirmation=False,
        needs_clarification=False,
        message=message,
    )
    return base
