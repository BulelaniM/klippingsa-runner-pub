"""Lightweight opt-in route; leaves legacy bot imports and dispatch untouched when off."""
from __future__ import annotations
import json
import os
from pathlib import Path

DEV_ROOT = Path('C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223')


def dispatch(root: Path, argv: list[str], *, runner=None):
    if not argv or argv[0] != 'run':
        return None
    selected = argv[1:3]
    explicit = selected == ['--channel', 'klippingsa']
    if argv[1:] and not explicit:
        return None
    if explicit and argv[3:] not in ([], ['--daily'], ['--prepare-modal'], ['--prepare-modal-slots']):
        raise ValueError('Use run --channel klippingsa [--daily | --prepare-modal | --prepare-modal-slots]')
    root=Path(root).resolve()
    enabled=explicit or os.environ.get('SA_BOT_KLIPPINGSA_STORY_FIRST')=='1'
    config_file=root/'config/klippingsa_story_first.json'
    override=os.environ.get('SA_BOT_KLIPPINGSA_STORY_CONFIG','').strip()
    prepare_slots = explicit and argv[3:] == ['--prepare-modal-slots']
    prepare_modal = prepare_slots or (explicit and argv[3:] == ['--prepare-modal'])
    if prepare_modal and not override:
        raise ValueError('--prepare-modal requires a KlippingSA story profile on D:')
    daily = explicit and (argv[3:] == ['--daily'] or not override)
    if daily and override:
        raise ValueError('Place topic profiles in the KlippingSA daily queue for --daily')
    if override:
        if not enabled:
            raise ValueError('A revision profile requires explicit KlippingSA story-first opt-in')
        if root!=DEV_ROOT.resolve():
            raise PermissionError('KlippingSA revision profiles are restricted to the approved DEV workspace')
        from klippingsa_story_paths import Storage
        config_file=Storage(root).input(override,allow_code_refs=False)
    config={}
    if config_file.is_file():
        try:
            config=json.loads(config_file.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError):
            if enabled:
                raise ValueError('Invalid KlippingSA story-first configuration')
        enabled=enabled or config.get('enabled') is True
    if override and (not config or config.get('channel')!='klippingsa'):
        raise ValueError('A revision profile must explicitly identify channel klippingsa')
    if not enabled:
        return None
    if root!=DEV_ROOT.resolve():
        raise PermissionError('KlippingSA story-first execution is restricted to the approved DEV workspace')
    for name in ('SA_BOT_NO_UPLOAD','SA_BOT_NO_PUBLISH','SA_VIRAL_BOT_DISABLE_UPLOADS','SA_VIRAL_BOT_NO_PUBLISH','PYTHONDONTWRITEBYTECODE'):
        os.environ[name]='1'
    from klippingsa_story_paths import Storage
    storage = Storage(root).configure_environment()
    if runner is None:
        from klippingsa_story_first import run as runner
    if daily:
        from klippingsa_daily import run_daily
        result = run_daily(root, storage, runner)
    else:
        if explicit:
            config.update(enabled=True, shorts_per_topic=2, minimum_long_seconds=None)
        if prepare_modal:
            config["modal_daily_bundle_only"] = True
        if prepare_slots:
            config["modal_independent_slots"] = True
        result=runner(root,config=config)
    # Escaped JSON survives redirected Windows consoles even when a title contains emoji.
    print(json.dumps(result, indent=2))
    if daily and sorted(row['kind'] for row in result.get('rendered', [])) == ['long', 'short', 'short']:
        return 0  # Daily production creates unpublished review files.
    return 0 if result.get('status')=='PASS' else 3
