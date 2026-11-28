#!/usr/bin/env python3
"""Prepare/deploy/verify/roll back five OpenClaw skills for the supplied MOOS lab.

This installer does not start MOOS, an agent, a query job, or a network service.
It does not change openclaw.json, credentials, or exec approval policies.
"""
import argparse
import ast
import base64
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zlib

REVISION = 'moos_skills_v1'
NAMES = ('moos-assistant', 'moos-mission-planner', 'moos-runtime-control',
         'moos-optimization', 'moos-log-analysis')
PAYLOAD_B64 = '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'
BASELINE = {'dashboard/moos_chat_tool.py': 'a96fd28b08dff6b38a0f204746f4e309e338ba7291406b2c8a225c9450ecc051', 'dashboard/chat_service.py': 'cc46f133fa48bc27e38458ac5670dc50fa10097777fce8e9f9a32eeb5924db92', 'dashboard/moos_chat_context.py': '8fabe149b056aae97f621514d7ccd5493dcd688b56cd6fc277075defcd2a85bd'}
TOOL_EXTENSION = "# MOOS_SKILLS_V1\n_run_before_skill_split = run\n\n\ndef run(request):\n    if isinstance(request, dict) and request.get('op') == 'skill_read':\n        try:\n            from moos_skill_catalog import read_skill\n            return read_skill(request)\n        except Exception as exc:\n            return {'ok': False, 'op': 'skill_read', 'error': str(exc)}\n    result = _run_before_skill_split(request)\n    if (isinstance(request, dict) and request.get('op', 'describe') == 'describe'\n            and result.get('ok')):\n        from moos_skill_catalog import REVISION, metadata\n        result['skills_revision'] = REVISION\n        result['skills'] = metadata()\n        result['operations'] = list(result.get('operations', [])) + ['skill_read']\n    return result\n# END_MOOS_SKILLS_V1\n\n"
HEALTH_EXTENSION = "\n# MOOS_SKILLS_V1\n_handle_before_skill_split = handle_request\n\n\ndef handle_request(request):\n    result = _handle_before_skill_split(request)\n    if isinstance(request, dict) and request.get('op') == 'health' and isinstance(result, dict):\n        from moos_skill_catalog import REVISION, NAMES\n        result['skills_revision'] = REVISION\n        result['skill_module_count'] = len(NAMES)\n        result['skill_loading'] = 'on_demand_instructions'\n    return result\n# END_MOOS_SKILLS_V1\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def save(path, value):
    atomic(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode(), 0o600)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def file_hash(path):
    return digest(path.read_bytes()) if path.is_file() else None


def directory_hash(path):
    rows = []
    if path.is_symlink():
        raise ValueError('目錄不能是符號連結：' + str(path))
    for p in sorted(path.rglob('*')):
        rel = str(p.relative_to(path))
        if p.is_symlink():
            rows.append((rel, 'symlink', os.readlink(p)))
        elif p.is_file():
            rows.append((rel, file_hash(p), stat.S_IMODE(p.stat().st_mode)))
        elif p.is_dir():
            rows.append((rel, 'directory'))
    return digest(json.dumps(rows, ensure_ascii=False).encode())


def parse_skill(text):
    if not text.startswith('---\n') or '\n---\n' not in text[4:]:
        raise ValueError('Skill 缺少 frontmatter')
    header = text.split('\n---\n', 1)[0][4:]
    fields = dict(line.split(':', 1) for line in header.splitlines())
    if set(fields) != {'name', 'description'}:
        raise ValueError('Skill frontmatter 欄位不符')
    name = fields['name'].strip()
    if not re.fullmatch('[a-z0-9-]{1,63}', name):
        raise ValueError('Skill 名稱不符')
    description = json.loads(fields['description'].strip())
    if not isinstance(description, str) or not description:
        raise ValueError('Skill description 無效')
    return name


def patch_tool(text):
    tree = ast.parse(text)
    guides = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'guide']
    if len(guides) != 1 or '# MOOS_SKILLS_V1' in text:
        raise ValueError('工具 guide 結構已變更，請提供最新版程式')
    guide = guides[0]
    lines = text.splitlines(keepends=True)
    lines[guide.lineno - 1:guide.end_lineno] = [
        'def guide(job_id):\n',
        '    from moos_skill_catalog import guide as modular_guide\n',
        '    return modular_guide(job_id)\n',
    ]
    text = ''.join(lines)
    tree = ast.parse(text)
    gates = [n for n in tree.body if isinstance(n, ast.If)
             and ast.dump(n.test) == ast.dump(ast.parse("__name__ == '__main__'", mode='eval').body)]
    if len(gates) != 1:
        raise ValueError('工具 __main__ 結構不符')
    lines = text.splitlines(keepends=True)
    lines.insert(gates[0].lineno - 1, '\n' + TOOL_EXTENSION + '\n')
    output = ''.join(lines)
    compile(output, 'moos_chat_tool.py', 'exec')
    return output


def source_guard(lab):
    for relative, expected in BASELINE.items():
        path = lab / relative
        if path.is_symlink() or file_hash(path) != expected:
            raise ValueError('程式與上傳版本不同，未進行覆蓋：' + relative)


def cli_info(name):
    tool = shutil.which('openclaw')
    if tool is None:
        raise ValueError('PATH 找不到 openclaw；請在原本可執行 openclaw 的終端機操作')
    result = subprocess.run([tool, 'skills', 'info', name, '--json'],
                            capture_output=True, text=True, timeout=30)
    text = result.stdout.strip()
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    return result.returncode, value


def verify_tree(root):
    for name in NAMES:
        path = root / 'openclaw-skill' / name / 'SKILL.md'
        text = path.read_text(encoding='utf-8')
        if parse_skill(text) != name:
            raise ValueError('Skill 名稱與目錄不符：' + name)
        for link in re.findall(r'\]\((references/[^)]+)\)', text):
            target = (path.parent / link).resolve()
            if not target.is_relative_to(path.parent.resolve()) or not target.is_file():
                raise ValueError('參考文件缺失或越界：' + link)
    compile((root / 'dashboard/moos_skill_catalog.py').read_text(encoding='utf-8'),
            'moos_skill_catalog.py', 'exec')


def stage(lab, store):
    if (store / 'active.json').is_file() and read(store / 'active.json').get('status') == 'active':
        raise ValueError('已啟用拆分版本；請改用 verify，不要重做 stage')
    source_guard(lab)
    payload = json.loads(zlib.decompress(base64.b64decode(PAYLOAD_B64)))
    staged = store / 'staged'
    manifest = {}
    for relative, text in payload.items():
        data = text.replace('__LAB_ROOT__', str(lab)).replace('__HOME__', str(Path.home())).encode()
        path = staged / relative
        if path.exists() and path.read_bytes() != data:
            raise ValueError('暫存文件已有不同內容，保留未覆蓋：' + str(path))
        atomic(path, data)
        manifest[relative] = digest(data)
    verify_tree(staged)
    save(store / 'staged_manifest.json', {'revision': REVISION, 'files': manifest})
    ignore = store / '.gitignore'
    if not ignore.exists():
        atomic(ignore, b'active.json\nstaged_manifest.json\nstaged/\n.install.lock\n')
    installer_copy = store / 'install_moos_skills_v1.py'
    if installer_copy.resolve() != Path(__file__).resolve():
        atomic(installer_copy, Path(__file__).read_bytes(), 0o755)
    return {'ok': True, 'status': 'staged', 'revision': REVISION,
            'skill_count': 5, 'staged_directory': str(staged),
            'active_skills_changed': False, 'processes_started': False}


def staged_files(store):
    manifest = read(store / 'staged_manifest.json')
    result = {}
    for relative, expected in manifest['files'].items():
        path = store / 'staged' / relative
        if not path.resolve().is_relative_to((store / 'staged').resolve()) or file_hash(path) != expected:
            raise ValueError('暫存內容已變更：' + relative)
        result[relative] = path.read_bytes()
    verify_tree(store / 'staged')
    return result


def undo(transaction, journal_path):
    # Check every path first so user edits cannot produce a partially applied rollback.
    for item in transaction['changes']:
        path = Path(item['path'])
        if item['kind'] == 'archive':
            backup = Path(item['backup'])
            if backup.exists():
                if path.exists() or directory_hash(backup) != item['before_hash']:
                    raise ValueError('封存或原位置已有變更，未自動復原：' + str(path))
            elif not path.exists() or directory_hash(path) != item['before_hash']:
                raise ValueError('找不到未變更的原 skill：' + str(path))
        elif file_hash(path) not in (item['after_hash'], item['before_hash']):
            raise ValueError('安裝後檔案已有其他修改，未自動覆蓋：' + str(path))
        if item['kind'] == 'file' and item['before_hash'] is not None:
            if file_hash(Path(item['backup'])) != item['before_hash']:
                raise ValueError('復原備份不符：' + item['backup'])
    for item in reversed(transaction['changes']):
        path = Path(item['path'])
        if item['kind'] == 'archive':
            if Path(item['backup']).exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(item['backup'], str(path))
        elif item['before_hash'] is None:
            path.unlink(missing_ok=True)
            # Remove only empty installer-created directories.
            parent = path.parent
            for _ in range(3):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        else:
            atomic(path, Path(item['backup']).read_bytes(), item['before_mode'])
    transaction['status'] = 'rolled_back'
    save(journal_path, transaction)


def activate(lab, store, workspace, managed):
    active = store / 'active.json'
    if active.is_file() and read(active).get('status') == 'active':
        return verify(lab, store, workspace, native=True)
    source_guard(lab)
    files = staged_files(store)
    for relative in ('dashboard/moos_runtime_env.py', 'dashboard/chat_questions.py',
                     'dashboard/fleet_catalog.py'):
        if not (lab / relative).is_file():
            raise ValueError('缺少既有相依檔案：' + relative)
    # Confirm discovered old entries are the expected source, not an unknown override.
    legacy = [(managed / 'moos-ivp-runner', 'moos-ivp-runner'),
              (workspace / 'skills/usv-analysis', 'usv-analysis')]
    for path, name in legacy:
        code, info = cli_info(name)
        if code or not isinstance(info, dict) or Path(info.get('baseDir', '')).resolve() != path.resolve():
            raise ValueError('舊 skill 載入位置與盤點不同，未更動：' + name)
        if path.is_symlink() or not (path / 'SKILL.md').is_file():
            raise ValueError('舊 skill 來源不符：' + str(path))
    old_project = lab / 'openclaw-skill/moos-ivp-runner'
    if old_project.exists():
        legacy.append((old_project, 'moos-ivp-runner'))
    for name in NAMES:
        for root in (lab / 'openclaw-skill', workspace / 'skills', managed):
            if (root / name).exists() or (root / name).is_symlink():
                raise ValueError('新名稱已有檔案，未覆蓋：' + str(root / name))
        code, info = cli_info(name)
        if code == 0 and isinstance(info, dict) and info.get('filePath'):
            raise ValueError('OpenClaw 已有同名 skill，未覆蓋：' + name)
    for relative in files:
        if (lab / relative).exists():
            raise ValueError('新增檔案已有內容，未覆蓋：' + relative)
    updates = {
        'dashboard/moos_chat_tool.py': patch_tool((lab / 'dashboard/moos_chat_tool.py').read_text()),
        'dashboard/chat_service.py': (lab / 'dashboard/chat_service.py').read_text() + '\n' + HEALTH_EXTENSION + '\n',
    }
    for relative, text in updates.items():
        compile(text, relative, 'exec')
    backup = lab / 'backups' / ('skill_split_v1_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8])
    backup.mkdir(parents=True, exist_ok=False)
    transaction = {'revision': REVISION, 'status': 'installing', 'backup': str(backup),
                   'workspace': str(workspace), 'managed': str(managed), 'changes': []}
    save(active, transaction)

    def replace_file(path, data):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError('目標不是一般檔案：' + str(path))
        previous = path.read_bytes() if path.exists() else None
        before_mode = stat.S_IMODE(path.stat().st_mode) if previous is not None else 0o644
        copy = backup / 'files' / str(len(transaction['changes']))
        if previous is not None:
            atomic(copy, previous, before_mode)
        item = {'kind': 'file', 'path': str(path), 'backup': str(copy),
                'before_hash': digest(previous) if previous is not None else None,
                'after_hash': digest(data), 'before_mode': before_mode}
        transaction['changes'].append(item)
        save(active, transaction)
        atomic(path, data, before_mode)

    try:
        for path, name in legacy:
            text = (path / 'SKILL.md').read_text(encoding='utf-8')
            if not re.search(r'^name:\s*' + re.escape(name) + r'\s*$', text, re.M):
                raise ValueError('舊 skill 名稱不符：' + str(path))
            archive = backup / 'legacy' / str(len(transaction['changes']))
            archive.parent.mkdir(parents=True, exist_ok=True)
            transaction['changes'].append({'kind': 'archive', 'path': str(path),
                                           'backup': str(archive), 'before_hash': directory_hash(path)})
            save(active, transaction)
            shutil.move(str(path), str(archive))
        for relative, data in files.items():
            replace_file(lab / relative, data)
            if relative.startswith('openclaw-skill/'):
                rel = Path(relative).relative_to('openclaw-skill')
                replace_file(workspace / 'skills' / rel, data)
        for relative, text in updates.items():
            replace_file(lab / relative, text.encode())
        verify_tree(lab)
        transaction['status'] = 'active'
        save(active, transaction)
        result = verify(lab, store, workspace, native=True)
        result.update(status='activated', backup=str(backup), restart_dashboard_required=True,
                      new_conversation_required=True, processes_started=False)
        return result
    except Exception:
        try:
            undo(transaction, active)
        except Exception as rollback_error:
            transaction['rollback_error'] = str(rollback_error)
            save(active, transaction)
        raise


def verify(lab, store, workspace, native=True):
    active = store / 'active.json'
    transaction = read(active) if active.is_file() else None
    enabled = transaction is not None and transaction.get('status') == 'active'
    if enabled:
        verify_tree(lab)
        for item in transaction['changes']:
            if item['kind'] == 'file' and file_hash(Path(item['path'])) != item['after_hash']:
                raise ValueError('檔案與啟用版本不同：' + item['path'])
            if item['kind'] == 'archive' and Path(item['path']).exists():
                raise ValueError('舊 skill 已重新出現：' + item['path'])
        for name in NAMES:
            source = lab / 'openclaw-skill' / name
            installed = workspace / 'skills' / name
            if directory_hash(source) != directory_hash(installed):
                raise ValueError('來源與部署副本不同：' + name)
        compile((lab / 'dashboard/moos_chat_tool.py').read_text(), 'moos_chat_tool.py', 'exec')
        compile((lab / 'dashboard/chat_service.py').read_text(), 'chat_service.py', 'exec')
        visible = []
        if native:
            for name in NAMES:
                code, info = cli_info(name)
                expected = workspace / 'skills' / name / 'SKILL.md'
                if (code or not isinstance(info, dict) or not info.get('eligible')
                        or info.get('disabled') or info.get('modelVisible') is False
                        or info.get('blockedByAllowlist') or info.get('blockedByAgentFilter')
                        or Path(info.get('filePath', '')).resolve() != expected.resolve()):
                    raise ValueError('OpenClaw 尚未正確載入：' + name)
                visible.append(name)
            for name in ('moos-ivp-runner', 'usv-analysis'):
                code, info = cli_info(name)
                if code == 0 and isinstance(info, dict) and info.get('eligible'):
                    raise ValueError('其他位置仍載入舊 skill：' + name)
        return {'ok': True, 'status': 'verified', 'revision': REVISION, 'skill_count': 5,
                'native_visible_skills': visible, 'backend_contracts_preserved': True,
                'runtime_tested': False, 'restart_dashboard_required': True}
    staged_files(store)
    source_guard(lab)
    return {'ok': True, 'status': 'staged_verified', 'revision': REVISION,
            'skill_count': 5, 'active_skills_changed': False, 'runtime_tested': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('stage', 'activate', 'verify', 'rollback'))
    parser.add_argument('--lab-root', type=Path, default=Path.home() / 'openclaw-moos-lab')
    parser.add_argument('--workspace', type=Path, default=Path.home() / '.openclaw/workspace')
    parser.add_argument('--managed-skills', type=Path, default=Path.home() / '.openclaw/skills')
    args = parser.parse_args()
    lab, workspace, managed = (p.expanduser().resolve() for p in (args.lab_root, args.workspace, args.managed_skills))
    store = lab / 'tools/skill_split_v1'
    store.mkdir(parents=True, exist_ok=True)
    with (store / '.install.lock').open('a+') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('另一個 skill 安裝／復原程序仍在執行')
        if args.operation == 'stage':
            result = stage(lab, store)
        elif args.operation == 'activate':
            result = activate(lab, store, workspace, managed)
        elif args.operation == 'verify':
            result = verify(lab, store, workspace)
        else:
            journal = store / 'active.json'
            transaction = read(journal)
            if transaction.get('status') == 'rolled_back':
                result = {'ok': True, 'status': 'already_rolled_back'}
            else:
                undo(transaction, journal)
                result = {'ok': True, 'status': 'rolled_back', 'restart_dashboard_required': True}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc),
                          'note': '未啟動任何MOOS或分析工作；若啟用失敗，請檢查active.json的復原狀態。'},
                         ensure_ascii=False, indent=2))
        sys.exit(1)
