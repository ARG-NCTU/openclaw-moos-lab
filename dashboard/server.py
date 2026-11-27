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
import datetime as dt
import json
import logging
import os
from http.server import (
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path
from urllib.parse import urlsplit

import action_router
import natural_language


LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser()

DASHBOARD_DIR = LAB_ROOT / "dashboard"
STATIC_DIR = DASHBOARD_DIR / "static"
LOG_DIR = DASHBOARD_DIR / "logs"
SERVER_LOG = LOG_DIR / "web_server.log"

MAX_REQUEST_BYTES = 64 * 1024


def timestamp():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class DashboardHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(
            *args,
            directory=str(STATIC_DIR),
            **kwargs,
        )

    def end_headers(self):
        self.send_header(
            "X-Content-Type-Options",
            "nosniff",
        )
        self.send_header(
            "X-Frame-Options",
            "DENY",
        )
        self.send_header(
            "Referrer-Policy",
            "no-referrer",
        )
        self.send_header(
            "Content-Security-Policy",
            (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self'; "
                "img-src 'self' data:; "
                "connect-src 'self'; "
                "frame-src http://127.0.0.1:6080; "
                "object-src 'none'; "
                "base-uri 'none'; "
                "frame-ancestors 'none'"
            ),
        )
        super().end_headers()

    def log_message(self, format_string, *args):
        logging.info(
            "%s %s",
            self.client_address[0],
            format_string % args,
        )

    def send_json(self, status_code, document):
        body = json.dumps(
            document,
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")

        self.send_response(status_code)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )
        self.send_header(
            "Content-Length",
            str(len(body)),
        )
        self.send_header(
            "Cache-Control",
            "no-store",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path

        if path == "/api/health":
            self.send_json(
                200,
                {
                    "ok": True,
                    "service": "moos-lab-dashboard",
                    "status": "ready",
                    "checked_at": timestamp(),
                },
            )
            return

        if path.startswith("/api/"):
            self.send_json(
                404,
                {
                    "ok": False,
                    "error": "找不到 API endpoint",
                },
            )
            return

        if path == "/":
            self.path = "/index.html"

        super().do_GET()

    def do_POST(self):
        # DATASET_MANAGER_HTTP_V1
        if urlsplit(self.path).path in {
            "/api/workspace",
            "/api/log-chunk",
        }:
            from dataset_manager import handle_http
            handle_http(self)
            return

        path = urlsplit(self.path).path

        if path not in {
            "/api/action",
            "/api/natural-language",
            "/api/chat",
        }:
            self.send_json(
                404,
                {
                    "ok": False,
                    "error": "找不到 API endpoint",
                },
            )
            return

        content_type = (
            self.headers.get("Content-Type", "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )

        if content_type != "application/json":
            self.send_json(
                415,
                {
                    "ok": False,
                    "error": (
                        "Content-Type 必須是 "
                        "application/json"
                    ),
                },
            )
            return

        content_length = self.headers.get(
            "Content-Length"
        )

        if content_length is None:
            self.send_json(
                411,
                {
                    "ok": False,
                    "error": "缺少 Content-Length",
                },
            )
            return

        try:
            body_size = int(content_length)
        except ValueError:
            self.send_json(
                400,
                {
                    "ok": False,
                    "error": "Content-Length 無效",
                },
            )
            return

        if (
            body_size < 1
            or body_size > MAX_REQUEST_BYTES
        ):
            self.send_json(
                413,
                {
                    "ok": False,
                    "error": "請求內容過大或為空",
                },
            )
            return

        try:
            body = self.rfile.read(body_size)
            request = json.loads(
                body.decode("utf-8")
            )
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            self.send_json(
                400,
                {
                    "ok": False,
                    "error": "請求不是有效 JSON",
                },
            )
            return

        if not isinstance(request, dict):
            self.send_json(
                400,
                {
                    "ok": False,
                    "error": (
                        "JSON 根節點必須是 object"
                    ),
                },
            )
            return

        # OPENCLAW_CHAT_HTTP_V1
        if path == "/api/chat":
            try:
                from chat_service import handle_request
                result = handle_request(request)
            except Exception:
                logging.exception("OpenClaw chat error")
                self.send_json(
                    500,
                    {
                        "ok": False,
                        "error": "聊天室服務錯誤，請查看伺服器日誌",
                    },
                )
                return

            self.send_json(
                200 if result.get("ok") else 400,
                result,
            )
            return

        if path == "/api/natural-language":
            try:
                result = (
                    natural_language.parse_command(
                        request.get("command")
                    )
                )
            except ValueError as exc:
                result = {
                    "schema_version": 1,
                    "ok": False,
                    "action_request": None,
                    "requires_confirmation": False,
                    "needs_clarification": False,
                    "error": str(exc),
                }

            self.send_json(
                (
                    200
                    if result.get("ok")
                    else 400
                ),
                result,
            )
            return

        try:
            result = action_router.route(request)
        except Exception:
            logging.exception(
                "Unhandled action router error"
            )
            self.send_json(
                500,
                {
                    "ok": False,
                    "error": "伺服器內部錯誤",
                },
            )
            return

        self.send_json(
            200 if result.get("ok") else 400,
            result,
        )


def main():
    parser = argparse.ArgumentParser(
        description="MOOS Lab Dashboard API server"
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
    )
    args = parser.parse_args()

    if args.port < 1024 or args.port > 65535:
        raise ValueError(
            "port 必須介於 1024 和 65535"
        )

    STATIC_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )
    LOG_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    logging.basicConfig(
        filename=SERVER_LOG,
        level=logging.INFO,
        format=(
            "%(asctime)s %(levelname)s %(message)s"
        ),
    )

    server = DashboardServer(
        (args.host, args.port),
        DashboardHandler,
    )

    print(
        json.dumps(
            {
                "ok": True,
                "status": "serving",
                "url": (
                    f"http://{args.host}:{args.port}"
                ),
                "static_dir": str(STATIC_DIR),
            },
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
