#!/usr/bin/env python3
"""One explicit MOOS executable search path for CLI, Gateway tools and services."""
import argparse
import json
import os
import shutil
from pathlib import Path

REVISION = 'moos_runtime_env_v1'
CORE_APPS = ('pAntler', 'MOOSDB', 'pLogger', 'pShare', 'pHelmIvP',
             'uSimMarineV22', 'pMarinePIDV22', 'pNodeReporter', 'uQueryDB',
             'uPokeDB', 'uProcessWatch', 'pRealm')
VIEWER_APPS = ('pMarineViewer', 'Xvfb', 'x11vnc', 'websockify')
OPTIONAL_APPS = ('nsplug', 'alogscan', 'aloggrep', 'alogclip', 'alogview',
                 'uFldNodeComms', 'uFldNodeBroker', 'uFldShoreBroker', 'pHostInfo')


def lab_root(value=None):
    return Path(value or os.environ.get('OPENCLAW_MOOS_LAB_ROOT') or
                Path(__file__).resolve().parents[1]).expanduser().resolve()


def read_config(root):
    path = root / 'config/runtime_environment.json'
    if not path.exists():
        return {'schema_version': 1, 'bin_dirs': []}
    doc = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(doc, dict) or doc.get('schema_version') != 1:
        raise ValueError('runtime_environment.json schema_version 必須為 1')
    entries = doc.get('bin_dirs')
    if not isinstance(entries, list) or any(not isinstance(p, str) or
            not Path(p).expanduser().is_absolute() for p in entries):
        raise ValueError('runtime_environment.json bin_dirs 必須是絕對路徑清單')
    return doc


def configure_runtime_environment(root=None, environ=None):
    root = lab_root(root)
    env = os.environ if environ is None else environ
    config = read_config(root)
    candidates = [Path(p).expanduser() for p in config['bin_dirs']]
    # Existing installation locations only; no shell startup file is sourced.
    candidates += [root.parent / 'moos-ivp/bin', Path.home() / 'moos-ivp/bin']
    additions = []
    for directory in candidates:
        directory = directory.resolve()
        if directory.is_dir() and str(directory) not in additions:
            additions.append(str(directory))
    # Preserve the inherited environment (including OpenClaw/Ollama discovery).
    inherited = env.get('PATH', os.defpath).split(os.pathsep)
    paths = list(dict.fromkeys(additions + inherited))
    env['PATH'] = os.pathsep.join(paths)
    return {'revision': REVISION, 'config_file': str(root / 'config/runtime_environment.json'),
            'configured_bin_dirs': additions, 'path': env['PATH']}


def runtime_report(root=None):
    root = lab_root(root)
    configured = configure_runtime_environment(root)
    paths = {name: shutil.which(name) for name in CORE_APPS + VIEWER_APPS + OPTIONAL_APPS}
    core_missing = [name for name in CORE_APPS if not paths[name]]
    viewer_missing = [name for name in VIEWER_APPS if not paths[name]]
    return {'revision': REVISION, 'ok': not core_missing,
            'viewer_ready': not viewer_missing, 'configured_bin_dirs': configured['configured_bin_dirs'],
            'missing_core': core_missing, 'missing_viewer': viewer_missing,
            'executables': paths, 'processes_started': False,
            'scope': 'Executable lookup only; mission behavior and shared libraries require runtime verification.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab-root', type=Path)
    args = parser.parse_args()
    try:
        report = runtime_report(args.lab_root)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        raise SystemExit(0 if report['ok'] else 1)
    except (ValueError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
