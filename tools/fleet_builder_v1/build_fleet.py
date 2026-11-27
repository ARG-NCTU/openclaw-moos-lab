#!/usr/bin/env python3
"""Generate local MOOS fleet files only. Never launches or signals processes."""
import argparse
import datetime as dt
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
from pathlib import Path

NAME = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
COLORS = {"yellow", "red", "green", "cyan", "orange", "magenta", "white", "dodger_blue"}


def number(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: expected a number")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label}: expected {low} <= value <= {high}")
    return value


def port(value, label):
    if type(value) is not int:
        raise ValueError(f"{label}: expected integer port")
    return number(value, label, 1024, 65535)


def point(value, label):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{label}: expected [x, y]")
    return [number(v, label, -50000, 50000) for v in value]


def validate(doc):
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError("Expected schema_version=1 object")
    fleet_id = doc.get("fleet_id", "")
    if not isinstance(fleet_id, str) or not NAME.fullmatch(fleet_id):
        raise ValueError("Invalid fleet_id")
    number(doc.get("warp"), "warp", 1, 20)
    shoreside = doc.get("shoreside")
    if not isinstance(shoreside, dict):
        raise ValueError("shoreside must be an object")
    used_ports = set()
    for key in ("moos_port", "share_port"):
        value = port(shoreside.get(key), f"shoreside.{key}")
        if value in used_ports:
            raise ValueError("Duplicate port")
        used_ports.add(value)
    boats = doc.get("boats")
    if not isinstance(boats, list) or not boats:
        raise ValueError("boats must be a non-empty list")
    names = {"shoreside"}
    for boat in boats:
        if not isinstance(boat, dict):
            raise ValueError("Each boat must be an object")
        name = boat.get("name", "")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in names:
            raise ValueError(f"Invalid or duplicate boat name: {name!r}")
        names.add(name)
        for key in ("moos_port", "share_port"):
            value = port(boat.get(key), f"{name}.{key}")
            if value in used_ports:
                raise ValueError(f"Duplicate port: {value}")
            used_ports.add(value)
        point(boat.get("start"), f"{name}.start")
        point(boat.get("return_point"), f"{name}.return_point")
        route = boat.get("waypoints")
        if not isinstance(route, list) or len(route) < 2:
            raise ValueError(f"{name}: at least two waypoints required")
        for p in route:
            point(p, f"{name}.waypoints")
        if all(p == route[0] for p in route):
            raise ValueError(f"{name}: route must have distinct points")
        number(boat.get("heading"), f"{name}.heading", 0, 359.999999)
        number(boat.get("speed"), f"{name}.speed", 0.1, 4)
        number(boat.get("return_speed"), f"{name}.return_speed", 0.1, 4)
        if boat.get("color") not in COLORS:
            raise ValueError(f"{name}: unsupported color")
    return doc


def fmt(value):
    return format(value, ".12g")


def xy(p):
    return ",".join(fmt(v) for v in p)


def block(name, body):
    return f"ProcessConfig = {name}\n{{\n{body.strip()}\n}}\n\n"


def extract(text):
    # Template blocks have a closing brace on a line of its own.
    pattern = r"^\s*ProcessConfig\s*=\s*(\w+)\s*\{(.*?)^\s*\}"
    result = {}
    for m in re.finditer(pattern, text, flags=re.M | re.S):
        if m[1] in result:
            raise ValueError(f"Duplicate template block: {m[1]}")
        result[m[1]] = m[2]
    for name in ("pLogger", "uSimMarineV22", "pHelmIvP", "pMarinePIDV22", "pNodeReporter", "pMarineViewer"):
        if name not in result:
            raise ValueError(f"Template is missing {name}")
    return result


def setting(body, key, value):
    pattern = rf"(?im)^\s*{re.escape(key)}\s*=.*$"
    if len(re.findall(pattern, body)) != 1:
        raise ValueError(f"Expected one template setting: {key}")
    return re.sub(pattern, f"  {key} = {value}", body)


def header(port_number, name, warp, origin):
    return (f"ServerHost = 127.0.0.1\nServerPort = {port_number}\n"
            f"Community = {name}\nMOOSTimeWarp = {fmt(warp)}\n"
            f"LatOrigin = {fmt(origin[0])}\nLongOrigin = {fmt(origin[1])}\n\n")


def antler(apps):
    return block("ANTLER", "  MSBetweenLaunches = 100\n" + "\n".join(
        f"  Run = {app} @ NewConsole = false" for app in apps))


def behaviors(boat):
    name = boat["name"]
    return f"""initialize DEPLOY = false
initialize RETURN = false
initialize MOOS_MANUAL_OVERRIDE = true
initialize MISSION = pending

Behavior = BHV_Waypoint
{{
  name = survey_{name}
  pwt = 100
  condition = DEPLOY = true
  condition = RETURN = false
  perpetual = false
  endflag = RETURN = true
  speed = {fmt(boat['speed'])}
  points = {':'.join(xy(p) for p in boat['waypoints'])}
  repeat = 0
  lead = 8
  lead_damper = 1
  lead_to_start = true
  capture_line = true
  capture_radius = 5
  slip_radius = 15
  efficiency_measure = all
  visual_hints = vertex_color={boat['color']},edge_color={boat['color']}
}}

Behavior = BHV_Waypoint
{{
  name = return_{name}
  pwt = 100
  condition = DEPLOY = true
  condition = RETURN = true
  perpetual = false
  speed = {fmt(boat['return_speed'])}
  point = {xy(boat['return_point'])}
  capture_radius = 2
  slip_radius = 8
  endflag = RETURN = false
  endflag = DEPLOY = false
  endflag = MISSION = complete
}}
"""


def build(doc, template, template_path, destination):
    blocks = extract(template)
    origin = []
    for key, low, high in (("LatOrigin", -90, 90), ("LongOrigin", -180, 180)):
        match = re.search(rf"(?im)^\s*{key}\s*=\s*([-+0-9.eE]+)", template)
        if not match:
            raise ValueError(f"Missing {key}")
        origin.append(number(float(match[1]), key, low, high))
    shore = doc["shoreside"]
    created = {}
    for boat in doc["boats"]:
        name = boat["name"]
        bdir = destination / name
        bdir.mkdir()
        apps = ["MOOSDB", "pLogger", "uSimMarineV22", "pMarinePIDV22", "pHelmIvP", "pNodeReporter", "pShare"]
        if "uProcessWatch" in blocks:
            apps.append("uProcessWatch")
        text = header(boat["moos_port"], name, doc["warp"], origin) + antler(apps)
        for app in apps:
            if app in ("MOOSDB", "pShare"):
                continue
            body = blocks[app]
            if app == "uSimMarineV22":
                start = boat["start"]
                body = setting(body, "start_pos", f"x={fmt(start[0])},y={fmt(start[1])},heading={fmt(boat['heading'])},speed=0")
            elif app == "pHelmIvP":
                body = setting(body, "behaviors", "vehicle.bhv")
            elif app == "pNodeReporter":
                body = setting(body, "platform_color", boat["color"])
            text += block(app, body)
        share = ["  AppTick = 4", "  CommsTick = 4", f"  input = route=127.0.0.1:{boat['share_port']}"]
        for src, dst in (("NODE_REPORT_LOCAL", "NODE_REPORT"), ("NODE_REPORT_LOCAL", f"FLEET_REPORT_{name.upper()}"), ("VIEW_POINT", "VIEW_POINT"),
                         ("VIEW_SEGLIST", "VIEW_SEGLIST"), ("VIEW_POLYGON", "VIEW_POLYGON"),
                         ("APPCAST", "APPCAST"), ("MISSION", f"MISSION_{name.upper()}")):
            share.append(f"  output = src_name={src},dest_name={dst},route=127.0.0.1:{shore['share_port']}")
        text += block("pShare", "\n".join(share))
        (bdir / "vehicle.moos").write_text(text, encoding="utf-8")
        (bdir / "vehicle.bhv").write_text(behaviors(boat), encoding="utf-8")
        created[name] = {"moos": f"{name}/vehicle.moos", "behavior": f"{name}/vehicle.bhv"}
    sdir = destination / "shoreside"
    sdir.mkdir()
    text = header(shore["moos_port"], "shoreside", doc["warp"], origin)
    text += antler(["MOOSDB", "pLogger", "pShare"])
    text += block("pLogger", blocks["pLogger"])
    share = ["  AppTick = 4", "  CommsTick = 4", f"  input = route=127.0.0.1:{shore['share_port']}"]
    for boat in doc["boats"]:
        for variable in ("DEPLOY", "RETURN", "MOOS_MANUAL_OVERRIDE"):
            for suffix in ("ALL", boat["name"].upper()):
                share.append(f"  output = src_name={variable}_{suffix},dest_name={variable},route=127.0.0.1:{boat['share_port']}")
        share.append(f"  output = src_name=APPCAST_REQ,dest_name=APPCAST_REQ,route=127.0.0.1:{boat['share_port']}")
    text += block("pShare", "\n".join(share))
    # Retain visual settings, remove original single-community control widgets.
    visual = "\n".join(line for line in blocks["pMarineViewer"].splitlines()
        if not re.match(r"\s*(?:button_\w+|action\+?|right_context\[[^]]+\]|left_context\[[^]]+\])\s*=", line, re.I))
    text += block("pMarineViewer", visual)
    (sdir / "shoreside.moos").write_text(text, encoding="utf-8")
    (destination / "fleet.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"schema_version": 1, "status": "generated_only", "fleet_id": doc["fleet_id"],
        "boat_count": len(doc["boats"]), "warp": doc["warp"], "origin": origin,
        "template": str(template_path), "template_sha256": hashlib.sha256(template.encode()).hexdigest(),
        "shoreside": {"moos": "shoreside/shoreside.moos", **shore}, "boats": created,
        "capabilities": ["independent_waypoint_missions", "boat_to_shore_node_reports", "broadcast_and_per_boat_controls"],
        "not_implemented": ["launcher", "dashboard_integration", "viewer_service_switching", "interboat_contact_sharing", "collision_avoidance"],
        "processes_started": False}
    (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    root = args.lab_root.expanduser().resolve()
    template_path = root / "missions/s1_alpha_headless/alpha.moos"
    doc = validate(json.loads(args.config.expanduser().read_text(encoding="utf-8")))
    template = template_path.read_text(encoding="utf-8")
    parent = root / "missions/generated_fleets"
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".building_", dir=parent))
    try:
        manifest = build(doc, template, template_path, staging)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        destination = parent / f"{doc['fleet_id']}_{stamp}"
        if destination.exists():
            raise ValueError("Output already exists")
        staging.rename(destination)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(json.dumps({"ok": True, "status": "generated_only", "boat_count": manifest["boat_count"],
        "output": str(destination), "manifest": str(destination / "manifest.json"),
        "processes_started": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
