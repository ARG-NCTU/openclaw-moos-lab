#!/usr/bin/env python3
"""Validated fleet plans and immutable generated mission versions."""
import hashlib
import json
import math
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get('OPENCLAW_MOOS_LAB_ROOT', Path(__file__).resolve().parents[1])).expanduser().resolve()
BASE = ROOT / 'missions/generated_fleets'
COLORS = ['yellow', 'cyan', 'magenta', 'orange', 'green', 'red', 'white', 'dodger_blue']
NAMES = ['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf', 'hotel']
MAX_PLAN_BOATS = 64
GEOMETRY_REVISION = 'structured_geometry_v1'


def only(doc, allowed, label):
    if not isinstance(doc, dict):
        raise ValueError(label + ' 必須是 object')
    unknown = set(doc) - set(allowed)
    if unknown:
        raise ValueError(label + ' 不支援欄位：' + ', '.join(sorted(unknown)))


def normalize(plan):
    from fleet_service import builder
    module = builder()
    only(plan, {'fleet_id', 'warp', 'boats', 'triangle'}, 'plan')
    if ('boats' in plan) == ('triangle' in plan):
        raise ValueError('plan 必須且只能指定 boats 或 triangle')
    raw = plan.get('boats')
    if 'triangle' in plan:
        shape = plan['triangle']
        only(shape, {'count', 'origin', 'spacing', 'width', 'height', 'speed', 'return_speed', 'names', 'starts'}, 'triangle')
        if 'starts' in shape:
            if 'origin' in shape or 'spacing' in shape:
                raise ValueError('triangle.starts 與 origin/spacing 不可混用；請保留逐船起點或選擇原點加間隔')
            values = shape['starts']
            if not isinstance(values, list) or not 1 <= len(values) <= MAX_PLAN_BOATS:
                raise ValueError(f'triangle.starts 必須有 1 至 {MAX_PLAN_BOATS} 個起點')
            count = shape.get('count', len(values))
            if type(count) is not int or count != len(values):
                raise ValueError('triangle.count 必須為整數並等於 starts 的長度；也可省略 count')
            starts = [module.point(point, f'triangle.starts[{i}]') for i, point in enumerate(values)]
            if len({tuple(point) for point in starts}) != len(starts):
                raise ValueError('triangle.starts 不可包含重複起點')
        else:
            count = shape.get('count')
            if type(count) is not int or not 1 <= count <= MAX_PLAN_BOATS:
                raise ValueError(f'count 必須是 1 至 {MAX_PLAN_BOATS} 的整數；此為目前對話入口資源上限')
            origin = module.point(shape.get('origin', [0, -20]), 'triangle.origin')
            spacing = module.point(shape.get('spacing', [200, 0]), 'triangle.spacing')
            if count > 1 and spacing == [0, 0]:
                raise ValueError('多船三角形範例的起點間距不可為零')
            starts = [[origin[k] + spacing[k] * i for k in (0, 1)] for i in range(count)]
        width = module.number(shape.get('width', 80), 'triangle.width', .1, 50000)
        height = module.number(shape.get('height', 60), 'triangle.height', .1, 50000)
        names = shape.get('names')
        if names is not None and (not isinstance(names, list) or len(names) != count):
            raise ValueError('names 的長度必須等於 count')
        raw = []
        for i in range(count):
            x, y = starts[i]
            name = names[i] if names is not None else (NAMES[i] if i < len(NAMES) else f'vessel_{i+1:03}')
            raw.append({'name': name, 'start': [x, y],
                        'waypoints': [[x, y], [x+width, y], [x+width/2, y-height], [x, y]],
                        'speed': shape.get('speed', 1.2), 'return_speed': shape.get('return_speed', 2.0)})
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PLAN_BOATS:
        raise ValueError(f'boats 必須是 1 至 {MAX_PLAN_BOATS} 艘船的清單')
    boats = []
    for i, item in enumerate(raw):
        only(item, {'name', 'start', 'heading', 'waypoints', 'return_point', 'speed', 'return_speed', 'color'}, 'boat')
        start = module.point(item.get('start'), 'boat.start')
        route = item.get('waypoints')
        if not isinstance(route, list) or not 2 <= len(route) <= 100:
            raise ValueError('每船 waypoints 必須有 2 至 100 點')
        for point in route:
            module.point(point, 'boat.waypoints')
        target = next((p for p in route if p != start), start)
        heading = math.degrees(math.atan2(target[0]-start[0], target[1]-start[1])) % 360
        boats.append({'name': item.get('name', f'vessel_{i+1:03}'), 'moos_port': 11001+i,
                      'share_port': 21001+i, 'color': item.get('color', COLORS[i % len(COLORS)]),
                      'start': start, 'heading': item.get('heading', heading), 'waypoints': route,
                      'return_point': item.get('return_point', start), 'speed': item.get('speed', 1.2),
                      'return_speed': item.get('return_speed', 2.0)})
    return module.validate({'schema_version': 1, 'fleet_id': plan.get('fleet_id'), 'warp': plan.get('warp', 3),
                            'shoreside': {'moos_port': 9100, 'share_port': 9200}, 'boats': boats})


def describe(doc):
    return {'geometry_revision': GEOMETRY_REVISION, 'fleet_id': doc['fleet_id'], 'boat_count': len(doc['boats']), 'warp': doc['warp'],
            'coordinate_units': 'meters in the mission local frame', 'defaults':
                {'speed_mps': 1.2, 'return_speed_mps': 2.0, 'triangle_width_m': 80, 'triangle_height_m': 60},
            'boats': [{key: b[key] for key in ('name', 'start', 'waypoints', 'return_point', 'speed', 'return_speed', 'heading', 'color')}
                      for b in doc['boats']],
            'capability_scope': 'independent_waypoint_missions; no interboat avoidance or coordination'}


def safe_dir(value):
    if not isinstance(value, str) or not value:
        raise ValueError('fleet_dir 必須是任務資料夾字串')
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    if not path.is_relative_to(BASE.resolve()) or not path.is_dir():
        raise ValueError('fleet_dir 必須位於 missions/generated_fleets')
    return path


def get(value):
    from fleet_service import builder
    path = safe_dir(value)
    doc = builder().validate(json.loads((path/'fleet.json').read_text(encoding='utf-8')))
    description = describe(doc)
    return {**description, 'fleet_dir': str(path),
            'plan': {'fleet_id': doc['fleet_id'], 'warp': doc['warp'], 'boats': description['boats']}}


def create(plan):
    from fleet_service import builder
    module = builder()
    doc = normalize(plan)
    template_path = ROOT / 'missions/s1_alpha_headless/alpha.moos'
    template = template_path.read_text(encoding='utf-8')
    fingerprint = hashlib.sha256(json.dumps(doc, sort_keys=True, allow_nan=False).encode() + template.encode()).hexdigest()
    BASE.mkdir(parents=True, exist_ok=True)
    destination = BASE / f"{doc['fleet_id']}_{fingerprint[:12]}"
    if destination.exists():
        if json.loads((destination/'fleet.json').read_text()) != doc:
            raise ValueError('版本目錄衝突，未覆蓋')
        return {**describe(doc), 'fleet_dir': str(destination), 'version': fingerprint[:12], 'duplicate': True,
                'status': 'generated_only', 'processes_started': False}
    staging = Path(tempfile.mkdtemp(prefix='.building_', dir=BASE))
    try:
        module.build(doc, template, template_path, staging)
        (staging/'plan_source.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        staging.rename(destination)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {**describe(doc), 'fleet_dir': str(destination), 'version': fingerprint[:12], 'duplicate': False,
            'status': 'generated_only', 'processes_started': False}


def listing():
    rows = []
    if BASE.is_dir():
        for path in BASE.iterdir():
            if path.name.startswith('.') or not path.is_dir():
                continue
            try:
                item = get(str(path))
                rows.append({k: item[k] for k in ('fleet_id', 'fleet_dir', 'boat_count', 'warp')})
            except (OSError, ValueError, TypeError, KeyError):
                continue
    rows.sort(key=lambda item: item['fleet_dir'])
    return {'fleets': rows[-100:], 'total_fleets': len(rows), 'truncated': len(rows) > 100}


def handle(request):
    action = request.get('action')
    if action == 'fleet_preview':
        data = describe(normalize(request.get('plan')))
    elif action == 'fleet_create':
        data = create(request.get('plan'))
    elif action == 'fleet_list':
        data = listing()
    elif action == 'fleet_get':
        data = get(request.get('fleet_dir'))
    else:
        raise ValueError('Unsupported fleet catalog action')
    return {'ok': True, 'data': data}
