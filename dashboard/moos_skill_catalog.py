#!/usr/bin/env python3
"""Read-only, fixed-name skill loader. No mission or shell execution."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

REVISION = 'moos_skills_v1'
ROOT = Path(os.environ.get('OPENCLAW_MOOS_LAB_ROOT', Path.home() / 'openclaw-moos-lab')).expanduser().resolve()
NAMES = (
    'moos-assistant', 'moos-mission-planner', 'moos-runtime-control',
    'moos-optimization', 'moos-log-analysis',
)
SKILL_ROOT = ROOT / 'openclaw-skill'
USAGE = ROOT / 'dashboard/logs/skill_usage'
RID = re.compile(r'[A-Za-z0-9_-]{8,56}')


def metadata():
    result = []
    for name in NAMES:
        text = _read(name, 'SKILL.md')
        description = next(line.split(':', 1)[1].strip() for line in text.splitlines() if line.startswith('description:'))
        result.append({'name': name, 'description': json.loads(description),
                       'path': str(SKILL_ROOT / name / 'SKILL.md')})
    return result


def _read(name, relative):
    if name not in NAMES:
        raise ValueError('不支援的 skill；僅可讀取五個已登錄模組')
    base = SKILL_ROOT / name
    path = base / relative
    if not path.resolve().is_relative_to(base.resolve()) or base.is_symlink() or path.is_symlink():
        raise ValueError('Skill 路徑不符')
    if not base.resolve().is_relative_to(SKILL_ROOT.resolve()):
        raise ValueError('Skill 必須位於專案 skill 來源目錄')
    if path.stat().st_size > 64 * 1024:
        raise ValueError('Skill 文件超過64KiB')
    return path.read_text(encoding='utf-8')


def _record(name, request_id, digest):
    USAGE.mkdir(parents=True, exist_ok=True, mode=0o700)
    turn = re.match(r'^([a-f0-9]{32})(?:-|$)', request_id)
    row = {'revision': REVISION, 'skill': name, 'request_id': request_id,
           'turn_id': turn[1] if turn else None, 'content_sha256': digest,
           'observed_at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
           'kind': 'instructions_read', 'mission_operation_executed': False}
    fd, temp = tempfile.mkstemp(prefix='.usage-', dir=USAGE)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(row, stream, ensure_ascii=False)
        os.replace(temp, USAGE / f'{time.time_ns()}_{uuid.uuid4().hex[:8]}.json')
    finally:
        Path(temp).unlink(missing_ok=True)


def read_skill(request):
    if not isinstance(request, dict) or set(request) - {'op', 'skill', 'request_id'}:
        raise ValueError('skill_read 僅接受 op、skill、request_id')
    if request.get('op') != 'skill_read':
        raise ValueError('此入口只處理 skill_read')
    name = request.get('skill')
    if not isinstance(name, str) or name not in NAMES:
        raise ValueError('未知的 skill 名稱')
    rid = request.get('request_id')
    if not isinstance(rid, str) or not RID.fullmatch(rid):
        raise ValueError('request_id 必須為8～56個英數、底線或連字號')
    text = _read(name, 'SKILL.md')
    references = {}
    for path in sorted((SKILL_ROOT / name / 'references').glob('*.md')):
        references['references/' + path.name] = _read(name, 'references/' + path.name)
    digest = hashlib.sha256(json.dumps({'instructions': text, 'references': references},
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    turn = re.match(r'^([a-f0-9]{32})(?:-|$)', rid)
    turn_id = turn[1] if turn else '__TURN_ID__'
    result = {'ok': True, 'op': 'skill_read', 'revision': REVISION,
              'read_only': True, 'skill': name, 'request_id': rid,
              'instructions': text.replace('__TURN_ID__', turn_id),
              'references': {k: v.replace('__TURN_ID__', turn_id) for k, v in references.items()},
              'content_sha256': digest,
              'note': '只載入工作指引；不代表任何任務已建立、啟動或完成'}
    try:
        _record(name, rid, digest)
    except OSError as exc:
        result['usage_record_error'] = str(exc)
    return result


def guide(turn_id):
    if not isinstance(turn_id, str) or not re.fullmatch('[a-f0-9]{32}', turn_id):
        raise ValueError('聊天室本輪識別碼格式無效')
    content = read_skill({'op': 'skill_read', 'skill': 'moos-assistant',
                          'request_id': turn_id + '-skill-assistant'})
    names = '\n'.join('- ' + item['name'] + ': ' + item['description'] for item in metadata())
    return ('\n【MOOS 模組化指引：' + REVISION + '】\n'
            '本輪識別碼：' + turn_id + '\n'
            '以下為本平台已部署的工作指引。專門任務先用 skill_read 按需載入，'
            '然後使用該模組列出的既有工具；skill_read 本身不執行任務。\n'
            + names + '\n\n' + content['instructions'])


def usage(limit=20, turn_id=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('limit 範圍為1～100')
    if turn_id is not None and not re.fullmatch('[a-f0-9]{32}', turn_id):
        raise ValueError('turn_id 格式無效')
    rows = []
    for path in sorted(USAGE.glob('*.json'), reverse=True):
        if path.stat().st_size > 4096:
            continue
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if turn_id is None or row.get('turn_id') == turn_id:
            rows.append(row)
        if len(rows) >= limit:
            break
    return {'ok': True, 'revision': REVISION, 'reads': rows,
            'note': '指引讀取紀錄，不是實驗執行／完成證據'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('describe', 'usage'))
    parser.add_argument('--limit', type=int, default=20)
    parser.add_argument('--turn-id')
    args = parser.parse_args()
    if args.operation == 'describe':
        result = {'ok': True, 'revision': REVISION, 'skills': metadata()}
    else:
        result = usage(args.limit, args.turn_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
