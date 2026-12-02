"""Local-only native Viewer transport. No mission commands or input injection API."""
import os
import shutil
from pathlib import Path

REVISION = "viewer_interactive_v1"
ASSETS = ("moos-viewer.html", "moos-viewer.js", "moos-viewer.css")


def prepare_web_root(lab_root, novnc_root):
    """Publish our client and the installed noVNC modules on the existing loopback port."""
    lab_root, novnc_root = Path(lab_root).resolve(), Path(novnc_root).resolve()
    if not (novnc_root / "core/rfb.js").is_file():
        raise ValueError("目前 noVNC 缺少 core/rfb.js；未啟動 Viewer")
    source = lab_root / "dashboard/viewer_web"
    target = lab_root / "dashboard/logs/viewer/web"
    if target.is_symlink():
        raise ValueError("Viewer web 目錄不能是符號連結")
    target.mkdir(parents=True, exist_ok=True)
    if not target.resolve().is_relative_to(lab_root):
        raise ValueError("Viewer web 路徑超出專案")
    for child in novnc_root.iterdir():
        if child.name in ASSETS:
            raise ValueError("noVNC 存在與互動頁面相同的名稱")
        link = target / child.name
        if link.is_symlink():
            if link.resolve() != child.resolve():
                raise ValueError("Viewer noVNC 連結來源不符：" + child.name)
        elif link.exists():
            raise ValueError("Viewer noVNC 資產名稱衝突：" + child.name)
        else:
            link.symlink_to(child, target_is_directory=child.is_dir())
    for name in ASSETS:
        asset = source / name
        if asset.is_symlink() or not asset.is_file():
            raise ValueError("互動 Viewer 資產缺失或路徑不符：" + name)
        destination = target / name
        if destination.is_symlink():
            raise ValueError("互動 Viewer 資產不能是符號連結")
        temp = target / ("." + name + ".tmp")
        shutil.copyfile(asset, temp)
        os.replace(temp, destination)
    return target


def runtime_status(state, processes, process_status, web_port=6080):
    """Report the live server's input flags, rather than assuming updated code is running."""
    state = state or {}
    modern = state.get("viewer_revision") == REVISION
    enabled = False
    record = processes.get("x11vnc", {})
    if process_status.get("x11vnc", {}).get("active"):
        pid = record.get("pid")
        if isinstance(pid, int) and pid >= 2:
            try:
                args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
                enabled = (b"-localhost" in args and b"-viewonly" not in args
                           and b"-viewonly_also" not in args
                           and any(b"x11vnc" in arg for arg in args))
            except OSError:
                pass
    base = f"http://127.0.0.1:{web_port}/"
    if modern:
        readonly = base + "moos-viewer.html?view_only=true"
        interactive = base + "moos-viewer.html?view_only=false"
    else:
        readonly = base + "vnc.html?autoconnect=true&resize=scale&view_only=true&reconnect=true"
        interactive = None
    return {
        "installed_viewer_revision": REVISION,
        "viewer_revision": state.get("viewer_revision", "legacy_read_only"),
        "input_enabled": enabled,
        "interactive_supported": bool(modern and enabled),
        "viewer_restart_required": bool(any(p.get("active") for p in process_status.values())
                                        and not (modern and enabled)),
        "view_only": not enabled,
        "default_view_only": True,
        "mode_scope": "per_browser_connection_not_access_control",
        "url": readonly,
        "interactive_url": interactive if modern and enabled else None,
    }
