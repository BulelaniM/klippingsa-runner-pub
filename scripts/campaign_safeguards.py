"""Local-only safeguards and evidence for the 2026-10-26 development campaign."""
import hashlib
import json
import pathlib
import shutil
import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORT = ROOT / 'reports' / 'plan_v3_free_complete_20261026'
PRODUCTION = pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True), encoding='utf-8')

def backup(relative):
    path = (ROOT / relative).resolve()
    path.relative_to(ROOT)
    target = REPORT / 'backups' / relative
    if path.exists() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return target

def inventory(root):
    result = {}
    for path in root.rglob('*'):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(p in {'__pycache__', '.git', '.pytest_cache', 'node_modules', 'vendor',
                     'backups', 'rollback', 'reports', 'openshorts_upstream'} for p in relative.parts):
            continue
        if path.suffix.lower() in {'.py', '.json', '.md', '.ps1', '.bat', '.txt'}:
            if any(s in path.name.lower() for s in ('token', 'credential', 'secret', '.env')):
                continue
            result[str(relative).replace('\\', '/')] = sha(path)
    return result

def baseline():
    path = REPORT / 'baseline.json'
    if path.exists():
        return
    REPORT.mkdir(parents=True, exist_ok=True)
    save_json(path, {'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     'dev_root': str(ROOT), 'development': inventory(ROOT),
                     'production_root': str(PRODUCTION),
                     'production': inventory(PRODUCTION) if PRODUCTION.exists() else None})
    for relative in ('bot.py', 'bot_editorial_pro.py', 'upload.py', 'gemini_request_scheduler.py',
                     'plan_v3_runtime_bridge.py', 'entity_assets.py', 'edit_compiler.py', 'README.md'):
        backup(relative)
    save_json(REPORT / 'checkpoint.json', {'phase': 'baseline', 'status': 'IN_PROGRESS',
                                          'production_mutation_authorized': False})

if __name__ == '__main__':
    baseline()
    print(str(REPORT))
