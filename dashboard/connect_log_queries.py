import ast
import shutil
from datetime import datetime
from pathlib import Path

HELPER = '''# LOG_QUERY_ROUTER_V1
def run_log_query_service(request):
    service = DASHBOARD_DIR / "log_query_service.py"
    if not service.is_file():
        raise ValueError("找不到日誌查詢服務")
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(service),
                json.dumps(request, ensure_ascii=False, allow_nan=False),
            ],
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=15,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("日誌查詢逾時") from exc

    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("日誌查詢服務未回傳有效 JSON") from exc

    if not isinstance(document, dict):
        raise ValueError("日誌查詢服務回傳格式不符")

    if completed.returncode != 0:
        document["ok"] = False

    return document


'''

BRANCH = '''        # LOG_QUERY_ROUTE_BRANCH_V1
        if isinstance(action, str) and action in {
            "get_log_datasets", "get_log_summary",
            "get_log_quality", "get_log_contacts",
        }:
            response = run_log_query_service(request)

            result = {
                "ok": response.get("ok") is True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
            }

            if result["ok"]:
                result["data"] = response.get("data")
            else:
                result["error"] = response.get(
                    "error", "日誌查詢失敗"
                )

            write_json_atomic(receipt_path, result)

            append_audit({
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": result["ok"],
                "dataset": request.get("dataset"),
                "community": request.get("community"),
                "contact": request.get("contact"),
            })

            return result

'''

WRAPPER = '''# LOG_NL_WRAPPER_V1
def parse_command(command):
    from log_natural_language import parse_log_command

    result = parse_log_command(command)
    if result is not None:
        return result

    return _parse_command_before_log_queries(command)


'''


def patch_router(text):
    helper_exists = "# LOG_QUERY_ROUTER_V1" in text
    branch_exists = "# LOG_QUERY_ROUTE_BRANCH_V1" in text

    if helper_exists and branch_exists:
        compile(text, "router", "exec")
        return text

    if helper_exists or branch_exists:
        raise ValueError("Router 修改不完整，停止自動套用")

    anchor = '        if action == "get_parameter_policy":'
    if text.count(anchor) != 1:
        raise ValueError("找不到唯一的 Router 插入位置")

    text = text.replace(anchor, BRANCH + anchor, 1)

    tree = ast.parse(text)
    route = next(
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "route"
    )

    lines = text.splitlines(keepends=True)
    lines.insert(route.lineno - 1, HELPER)
    result = "".join(lines)

    compile(result, "router", "exec")
    return result


def patch_nl(text):
    if "# LOG_NL_WRAPPER_V1" in text:
        compile(text, "natural_language", "exec")
        return text

    tree = ast.parse(text)
    functions = {
        n.name: n for n in tree.body
        if isinstance(n, ast.FunctionDef)
    }

    if "_parse_command_before_log_queries" in functions:
        raise ValueError("既有函式名稱衝突，未套用")

    parse = functions["parse_command"]
    if parse.decorator_list:
        raise ValueError("解析函式有 decorator，停止自動套用")

    lines = text.splitlines(keepends=True)
    line = lines[parse.lineno - 1]

    if not line.startswith("def parse_command("):
        raise ValueError("解析函式定義格式不符")

    lines[parse.lineno - 1] = line.replace(
        "def parse_command(",
        "def _parse_command_before_log_queries(",
        1,
    )

    lines.insert(functions["main"].lineno - 1, WRAPPER)
    result = "".join(lines)

    compile(result, "natural_language", "exec")
    return result


def main():
    changes = []

    for filename, patch in [
        ("dashboard/action_router.py", patch_router),
        ("dashboard/natural_language.py", patch_nl),
    ]:
        path = Path(filename)
        old = path.read_text(encoding="utf-8")
        changes.append((path, old, patch(old)))

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    for path, old, new in changes:
        if old == new:
            print(f"OK：已接入，不重複修改：{path}")
            continue

        backup = path.with_name(
            path.name + ".bak.log_queries." + stamp
        )
        shutil.copy2(path, backup)

        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(new, encoding="utf-8")
        temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)

        print(f"OK：已接入：{path}")
        print(f"備份：{backup}")


if __name__ == "__main__":
    main()
