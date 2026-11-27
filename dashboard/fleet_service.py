#!/usr/bin/env python3
"""Background service for independent multi-vehicle MOOS waypoint missions."""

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
import contextlib
import datetime as dt
import fcntl
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(os.environ.get('OPENCLAW_MOOS_LAB_ROOT', Path(__file__).resolve().parents[1])).expanduser().resolve()
STATE = ROOT / 'dashboard/logs/fleet_service.json'
STATE_LOCK = STATE.with_suffix('.lock')
LOCKS = [ROOT / 'optimizer/optimizer.lock', ROOT / 'experiment.lock', ROOT / 'batch.lock']
ACTIVE = {'starting', 'running', 'stopping'}
SCRIPT = Path(__file__).resolve()


def now():
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def read(path):
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


@contextlib.contextmanager
def state_lock():
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with STATE_LOCK.open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def within(path, parent):
    return path.resolve().is_relative_to(parent.resolve())


def proc(pid):
    try:
        parts = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return {'pid': int(pid), 'state': parts[0], 'pgid': int(parts[2]), 'sid': int(parts[3]), 'ticks': parts[19]}
    except (OSError, ValueError, IndexError):
        return None


def worker_alive(record):
    if not isinstance(record, dict) or type(record.get('pid')) is not int:
        return False
    info = proc(record['pid'])
    if not info or info['state'] == 'Z' or info['ticks'] != record.get('ticks'):
        return False
    try:
        args = Path(f"/proc/{record['pid']}/cmdline").read_bytes().split(b'\0')
        return str(SCRIPT).encode() in args and b'_worker' in args
    except OSError:
        return False


def status():
    doc = read(STATE)
    active = worker_alive(doc.get('worker'))
    state = doc.get('status', 'idle')
    if state in ACTIVE and not active:
        state = 'interrupted'
    public = {k: v for k, v in doc.items() if k not in {'processes', 'worker'}}
    if active and doc.get('run_dir') and (Path(doc['run_dir']) / 'STOP').exists():
        state = 'stopping'
    if public:
        public['status'] = state
    return {'ok': True, 'schema_version': 1, 'status': state, 'active': active,
            'checked_at': now(), 'job': public or None,
            'cleanup_needed': bool(doc.get('cleanup_needed')) or
                (state == 'interrupted' and bool(owned_processes(Path(doc['run_dir']))))}


def write_job(job):
    with state_lock():
        current = read(STATE)
        if current.get('job_id') != job['job_id']:
            raise RuntimeError('Fleet job identity changed')
        job['updated_at'] = now()
        atomic(STATE, job)
        atomic(Path(job['run_dir']) / 'fleet_result.json', job)


def builder():
    path = ROOT / 'tools/fleet_builder_v1/build_fleet.py'
    spec = importlib.util.spec_from_file_location('installed_fleet_builder', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def preflight():
    sys.path.insert(0, str(ROOT / 'dashboard'))
    import experiment_service
    experiment_service.ensure_lab_idle()
    exp = experiment_service.public_state(experiment_service.read_state())
    if exp.get('active') and experiment_service.verified_job_process(experiment_service.read_state()):
        raise ValueError('A dashboard experiment is active')
    sys.path.insert(0, str(ROOT / 'bin'))
    import moos_guard
    remaining = moos_guard.find_lab_processes()
    if remaining:
        raise ValueError('Existing lab processes: ' + ','.join(str(p['pid']) for p in remaining))
    import moos_run_once
    blocked = moos_run_once.find_active_moos()
    if blocked:
        raise ValueError('Existing unmanaged MOOS processes: ' + blocked[:1000])


def acquire_locks():
    streams = []
    try:
        for path in LOCKS:
            path.parent.mkdir(parents=True, exist_ok=True)
            stream = path.open('a+')
            streams.append(stream)
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Lab resource is busy: ' + path.name)
        return streams
    except Exception:
        for stream in streams:
            stream.close()
        raise


def ports_free(doc):
    for record in [doc['shoreside'], *doc['boats']]:
        for key, kind in [('moos_port', socket.SOCK_STREAM), ('share_port', socket.SOCK_DGRAM)]:
            try:
                with socket.socket(socket.AF_INET, kind) as sock:
                    if kind == socket.SOCK_STREAM:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(('0.0.0.0', record[key]))
            except OSError as exc:
                raise ValueError(f"Port is unavailable: {record[key]} ({key})") from exc


def start(fleet_dir, timeout=300, viewer=True, request_id=None):
    if type(timeout) is not int or not 10 <= timeout <= 3600:
        raise ValueError('timeout must be an integer from 10 to 3600 wall-clock seconds')
    if type(viewer) is not bool:
        raise ValueError('viewer must be a boolean')
    fleet_dir = Path(fleet_dir).expanduser().resolve()
    if not within(fleet_dir, ROOT / 'missions/generated_fleets') or not fleet_dir.is_dir():
        raise ValueError('fleet_dir must be under missions/generated_fleets')
    module = builder()
    doc = module.validate(json.loads((fleet_dir / 'fleet.json').read_text(encoding='utf-8')))
    for app in ('pAntler', 'MOOSDB', 'pLogger', 'pShare', 'pHelmIvP', 'uSimMarineV22', 'pMarinePIDV22', 'pNodeReporter', 'uQueryDB', 'uPokeDB'):
        import shutil
        if not shutil.which(app):
            raise ValueError('Missing executable: ' + app)
    if viewer:
        import viewer_service
        viewer_service.require_components()
    with state_lock():
        current = status()
        if current['active']:
            raise ValueError('A fleet experiment is already active')
        preflight()
        streams = acquire_locks()
        job = None
        try:
            ports_free(doc)
            job_id = 'fleet_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:8]
            run = ROOT / 'runs' / job_id
            run.mkdir(parents=True, exist_ok=False)
            template_path = ROOT / 'missions/s1_alpha_headless/alpha.moos'
            template = template_path.read_text(encoding='utf-8')
            module.build(doc, template, template_path, run)
            # View all separated routes rather than retain the single-boat camera.
            shore_file = run / 'shoreside/shoreside.moos'
            import re
            points = [p for boat in doc['boats'] for p in boat['waypoints']]
            center = [(min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in (0, 1)]
            content = shore_file.read_text(encoding='utf-8')
            for key, value in [('set_pan_x', center[0]), ('set_pan_y', center[1])]:
                content = re.sub(rf'(?im)^\s*{key}\s*=.*$', f'  {key} = {value}', content)
            shore_file.write_text(content, encoding='utf-8')
            atomic(run / 'template_source.json', {'path': str(template_path), 'sha256': __import__('hashlib').sha256(template.encode()).hexdigest()})
            (run / 'template_source.moos').write_text(template, encoding='utf-8')
            job = {'schema_version': 1, 'job_id': job_id, 'fleet_id': doc['fleet_id'], 'status': 'starting',
                   'request_id': request_id, 'requested_at': now(), 'started_at': None, 'ended_at': None,
                   'run_dir': str(run), 'source_fleet_dir': str(fleet_dir), 'boat_count': len(doc['boats']),
                   'warp': doc['warp'], 'timeout_wall_seconds': timeout, 'viewer_requested': viewer,
                   'shoreside_mission': str(shore_file), 'boats': {b['name']: {'status': 'starting', 'moos_port': b['moos_port']} for b in doc['boats']},
                   'processes': [], 'worker': None, 'error': None, 'stop_reason': None, 'cleanup_needed': False}
            atomic(STATE, job)
            with (run / 'worker.log').open('ab', buffering=0) as log:
                process = subprocess.Popen([sys.executable, str(SCRIPT), '_worker', '--job-id', job_id,
                           '--lock-fds', ','.join(str(s.fileno()) for s in streams)], cwd=ROOT,
                           stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                           start_new_session=True, close_fds=True, pass_fds=tuple(s.fileno() for s in streams))
            info = proc(process.pid)
            if not info:
                raise ValueError('Fleet worker exited during launch; inspect ' + str(run / 'worker.log'))
            job['worker'] = {'pid': process.pid, 'ticks': info['ticks']}
            atomic(STATE, job)
        except Exception as exc:
            if job is not None:
                job.update(status='failed', ended_at=now(), error=str(exc))
                atomic(STATE, job)
            raise
        finally:
            # Close only. LOCK_UN would also release the inherited worker locks.
            for stream in streams:
                stream.close()
    return status()


def owned_processes(run):
    result = []
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():
            continue
        info = proc(int(path.name))
        if not info or info['state'] == 'Z' or info['pid'] == os.getpid():
            continue
        try:
            cwd = Path(os.readlink(path / 'cwd'))
            if within(cwd, run):
                result.append(info)
        except OSError:
            pass
    return result


def cleanup(run, children=()):
    signaled = []
    forced = []
    for sig, destination, wait in [(signal.SIGTERM, signaled, 4), (signal.SIGKILL, forced, 2)]:
        for item in owned_processes(run):
            current = proc(item['pid'])
            if current and current['ticks'] == item['ticks']:
                try:
                    os.kill(item['pid'], sig)
                    destination.append(item['pid'])
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            for process in children:
                process.poll()
            if not owned_processes(run):
                break
            time.sleep(.1)
    return {'term_signaled': signaled, 'force_killed': forced,
            'remaining_processes': owned_processes(run)}


def stop(expected_job_id=None, wait=12):
    with state_lock():
        job = read(STATE)
        if not job:
            return status()
        if expected_job_id is not None and expected_job_id != job.get('job_id'):
            raise ValueError('工作 ID 已變更，未停止其他任務；請重新查詢 fleet_status')
        run = Path(job['run_dir'])
        if not within(run, ROOT / 'runs') or not run.name.startswith('fleet_'):
            raise ValueError('Invalid fleet run path')
        if worker_alive(job.get('worker')):
            (run / 'STOP').touch()
        elif owned_processes(run) or job.get('status') in ACTIVE:
            streams = acquire_locks()
            try:
                job['cleanup'] = cleanup(run)
                job['cleanup_needed'] = bool(job['cleanup']['remaining_processes'])
                job['status'] = 'cleanup_incomplete' if job['cleanup_needed'] else 'stopped'
                job['stop_reason'] = 'user_requested_after_interruption'
                job['ended_at'] = now()
                atomic(STATE, job)
                atomic(run / 'fleet_result.json', job)
            finally:
                for stream in streams:
                    stream.close()
        else:
            return status()
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and status()['active']:
        time.sleep(.15)
    result = status()
    if result['active']:
        result['status'] = 'stopping'
        result['note'] = 'Stop requested; process cleanup has not finished yet'
    return result


class StopRequested(Exception):
    pass


def worker(job_id, lock_fds):
    for fd, path in zip(lock_fds, LOCKS):
        actual, expected = os.fstat(fd), path.stat()
        if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
            raise ValueError('Invalid inherited lab lock')
    if len(lock_fds) != len(LOCKS):
        raise ValueError('All three lab locks must be inherited')
    with state_lock():
        job = read(STATE)
    if job.get('job_id') != job_id or job.get('worker', {}).get('pid') != os.getpid():
        raise ValueError('Worker/job mismatch')
    run = Path(job['run_dir'])
    doc = read(run / 'fleet.json')
    children = []
    ants = []
    watched_ports = []
    last_port_check = [0.0]
    requested = [False]
    def handle_signal(signum, frame):
        requested[0] = True
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, handle_signal)
    def check():
        if requested[0] or (run / 'STOP').exists():
            raise StopRequested()
        for name, process in ants:
            if process.poll() is not None:
                raise RuntimeError(f'{name} pAntler exited unexpectedly ({process.returncode})')
        if time.monotonic() - last_port_check[0] > 1:
            for name, port_number in watched_ports:
                with socket.socket() as sock:
                    sock.settimeout(.2)
                    if sock.connect_ex(('127.0.0.1', port_number)) != 0:
                        raise RuntimeError(f'{name} MOOSDB connection was lost')
            last_port_check[0] = time.monotonic()
    def spawn(command, cwd, log_name):
        with (run / log_name).open('ab', buffering=0) as log:
            process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        children.append(process)
        info = proc(process.pid)
        job['processes'].append({'pid': process.pid, 'ticks': info['ticks'] if info else None,
                                 'command': command, 'cwd': str(cwd), 'log': str(run / log_name)})
        write_job(job)
        return process
    def queries(specs, wall_seconds, label):
        processes = {}
        for name, mission, conditions in specs:
            command = ['uQueryDB', str(mission), *['--condition=' + c for c in conditions],
                       '--wait=' + str(int(wall_seconds * max(1, doc['warp']) + 30))]
            processes[name] = spawn(command, mission.parent, f'{label}_{name}.log')
        deadline = time.monotonic() + wall_seconds
        while True:
            check()
            pending = []
            for name, process in processes.items():
                code = process.poll()
                if code is None:
                    pending.append(name)
                elif code != 0:
                    raise RuntimeError(f'{label}: {name} query failed ({code}); inspect its log')
            if not pending:
                return
            if time.monotonic() > deadline:
                raise TimeoutError(f'{label} timed out: ' + ', '.join(pending))
            time.sleep(.15)
    outcome = 'failed'
    try:
        job['started_at'] = now()
        write_job(job)
        missions = [('shoreside', run / 'shoreside/shoreside.moos', doc['shoreside']['moos_port'])]
        missions += [(b['name'], run / b['name'] / 'vehicle.moos', b['moos_port']) for b in doc['boats']]
        for name, mission, _ in missions:
            check()
            ants.append((name, spawn(['pAntler', str(mission)], mission.parent, f'antler_{name}.log')))
        deadline = time.monotonic() + 30
        for name, _, port_number in missions:
            while True:
                check()
                with socket.socket() as sock:
                    sock.settimeout(.2)
                    if sock.connect_ex(('127.0.0.1', port_number)) == 0:
                        break
                if time.monotonic() > deadline:
                    raise TimeoutError(f'{name} MOOSDB did not open port {port_number}')
                time.sleep(.15)
        watched_ports.extend((name, port_number) for name, _, port_number in missions)
        queries([(name, mission, ['IVPHELM_STATE=PARK']) for name, mission, _ in missions[1:]], 30, 'ready')
        # Verify every ship reaches shore, rather than trusting pShare's presence.
        queries([('shoreside', missions[0][1], [f"FLEET_REPORT_{b['name'].upper()}!=__missing__" for b in doc['boats']])], 25, 'shore_reports')
        for boat in job['boats'].values():
            boat.update(status='ready', ready_at=now())
        write_job(job)
        if job['viewer_requested']:
            # Finish the viewer's own lifecycle transaction before handling STOP.
            result = subprocess.run([sys.executable, str(ROOT / 'dashboard/viewer_service.py'), 'start',
                                     '--mission', str(missions[0][1])], cwd=ROOT, capture_output=True, text=True, timeout=35)
            try:
                viewer_data = json.loads(result.stdout)
            except ValueError:
                viewer_data = {'ok': False, 'error': result.stderr[-1500:] or result.stdout[-1500:]}
            job['viewer'] = viewer_data
            if result.returncode or not viewer_data.get('active'):
                raise RuntimeError('Viewer failed: ' + str(viewer_data.get('error', viewer_data)))
            write_job(job)
        check()
        deploy = spawn(['uPokeDB', str(missions[0][1]), '--quiet', 'RETURN_ALL=false',
                        'MOOS_MANUAL_OVERRIDE_ALL=false', 'DEPLOY_ALL=true'], missions[0][1].parent, 'deploy.log')
        deadline = time.monotonic() + 15
        while deploy.poll() is None:
            check()
            if time.monotonic() > deadline:
                raise TimeoutError('DEPLOY command timed out')
            time.sleep(.15)
        if deploy.returncode:
            raise RuntimeError('DEPLOY command failed; inspect deploy.log')
        job.update(status='running', deployed_at=now())
        completions = {}
        for name, mission, _ in missions[1:]:
            job['boats'][name].update(status='running', deploy_sent_at=now())
            completions[name] = spawn(['uQueryDB', str(mission), '--condition=MISSION=complete',
                                      '--wait=' + str(int(job['timeout_wall_seconds'] * max(1, doc['warp']) + 60))],
                                     mission.parent, f'completion_{name}.log')
        write_job(job)
        deadline = time.monotonic() + job['timeout_wall_seconds']
        while True:
            check()
            pending = []
            changed = False
            for name, process in completions.items():
                code = process.poll()
                if code is None:
                    pending.append(name)
                elif code != 0:
                    raise RuntimeError(f'{name}: completion query failed ({code})')
                elif job['boats'][name]['status'] != 'complete':
                    job['boats'][name].update(status='complete', completed_at=now(), completion_evidence='MISSION=complete', query_returncode=0)
                    changed = True
            if changed:
                write_job(job)
            if not pending:
                outcome = 'complete'
                break
            if time.monotonic() > deadline:
                raise TimeoutError('MISSION=complete not observed for: ' + ', '.join(pending))
            time.sleep(.15)
    except StopRequested:
        outcome = 'stopped'
        job['stop_reason'] = 'user_requested'
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        outcome = 'timeout'
        job['error'] = str(exc)
    except Exception as exc:
        job['error'] = str(exc)
    finally:
        job['status'] = 'stopping' if outcome == 'stopped' else 'cleaning_up'
        write_job(job)
        job['cleanup'] = cleanup(run, children)
        job['cleanup_needed'] = bool(job['cleanup']['remaining_processes'])
        job['status'] = 'cleanup_incomplete' if job['cleanup_needed'] else outcome
        for boat in job['boats'].values():
            if boat['status'] != 'complete':
                boat['status'] = outcome
        job['ended_at'] = now()
        job['alog_files'] = [str(p) for p in sorted(run.rglob('*.alog'))]
        write_job(job)
        for fd in lock_fds:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status')
    sub.add_parser('stop')
    launch = sub.add_parser('start')
    launch.add_argument('--fleet-dir', type=Path, required=True)
    launch.add_argument('--timeout', type=int, default=300)
    launch.add_argument('--no-viewer', action='store_true')
    internal = sub.add_parser('_worker', help=argparse.SUPPRESS)
    internal.add_argument('--job-id', required=True)
    internal.add_argument('--lock-fds', required=True)
    args = parser.parse_args()
    try:
        if args.action == '_worker':
            worker(args.job_id, [int(v) for v in args.lock_fds.split(',')])
            return 0
        if args.action == 'start':
            result = start(args.fleet_dir, args.timeout, not args.no_viewer)
        elif args.action == 'stop':
            result = stop()
        else:
            result = status()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stdout)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
