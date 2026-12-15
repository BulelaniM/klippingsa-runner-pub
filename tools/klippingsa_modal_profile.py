"""Isolated KlippingSA Modal login; never read or modify the Paper Trail profile."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from klippingsa_story_paths import Storage

PROFILE = 'klipza5'
FORBIDDEN_WORKSPACES = frozenset({'bulelani59'})


def expected_workspace():
    override = os.environ.get('SA_BOT_KLIPPINGSA_MODAL_WORKSPACE', '').strip()
    workspace = override or PROFILE
    if workspace.casefold() in FORBIDDEN_WORKSPACES:
        raise ValueError('Paper Trail Modal workspace is forbidden for KlippingSA')
    return workspace


def profile_environment():
    storage = Storage().configure_environment()
    config = storage.output('cache/modal/klipza5.toml')
    env = dict(os.environ)
    for key in ('MODAL_TOKEN_ID', 'MODAL_TOKEN_SECRET'):
        env.pop(key, None)
    env.update(MODAL_CONFIG_PATH=str(config), MODAL_PROFILE=PROFILE,
               SA_BOT_NO_UPLOAD='1', SA_BOT_NO_PUBLISH='1',
               SA_VIRAL_BOT_DISABLE_UPLOADS='1', SA_VIRAL_BOT_NO_PUBLISH='1',
               PYTHONDONTWRITEBYTECODE='1', NO_COLOR='1', COLUMNS='180')
    return storage, config, env


def status(verify=False):
    storage, config, env = profile_environment()
    result = {'status': 'AUTH_REQUIRED', 'profile': PROFILE,
              'config_path': str(config), 'paper_trail_profile_touched': False}
    if not config.exists():
        return result
    settings = tomllib.loads(config.read_text(encoding='utf-8'))
    section = settings.get(PROFILE, {})
    if not all(section.get(k) for k in ('token_id', 'token_secret')):
        return result
    result['status'] = 'CONFIGURED_NOT_VERIFIED'
    if verify:
        check = subprocess.run([sys.executable, '-B', '-m', 'modal', 'token', 'info',
                                '--profile', PROFILE], env=env, capture_output=True,
                               text=True, timeout=45)
        # The CLI includes token identifiers: never forward its raw output.
        plain = re.sub(r'\x1b\[[0-9;]*m', '', check.stdout)
        match = re.search(r'Workspace:\s+([^\s(]+)', plain)
        workspace = match.group(1) if match else None
        expected = expected_workspace()
        result.update(status='PASS' if check.returncode == 0 and workspace == expected else 'HOLD',
                      workspace=workspace, verified=check.returncode == 0)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['status', 'auth'])
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.action == 'auth':
        storage, config, env = profile_environment()
        config.parent.mkdir(parents=True, exist_ok=True)
        if config.exists():
            raise SystemExit('Existing KlippingSA credentials preserved; inspect status before reauthorizing.')
        log = storage.output('reports')/('modal_klipza5_auth_'+uuid.uuid4().hex[:8]+'.log')
        print(json.dumps({'status': 'WAITING_FOR_BROWSER_AUTH', 'profile': PROFILE,
                          'config_path': str(config), 'auth_log': str(log)}), flush=True)
        with log.open('xb') as stream:
            manual = ('import runpy,sys; import modal.token_flow as flow; '
                      'flow.open_url=lambda url:False; '
                      'sys.argv=["modal","token","new","--profile","klipza5",'
                      '"--no-activate","--expires-in","7d"]; '
                      'runpy.run_module("modal",run_name="__main__")')
            auth = subprocess.run([sys.executable, '-B', '-c', manual],
                                  env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=600)
        if auth.returncode:
            print(json.dumps({'status': 'HOLD', 'reason': 'Modal browser authorization did not complete'}))
            return 2
    result = status(verify=args.verify or args.action == 'auth')
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'PASS' else 2


if __name__ == '__main__':
    raise SystemExit(main())
