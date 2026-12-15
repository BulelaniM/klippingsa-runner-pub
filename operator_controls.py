"""Runtime operator preferences; cannot grant rights, raise budgets or change OAuth."""
import json
import pathlib
from newsroom.common import write_json

CHANNELS=('klippingsa','the_paper_trail','cold_joburg')
DEFAULT={'paused':False,'auto_publish':True,'channels':{key:True for key in CHANNELS}}

def read(root):
    path=pathlib.Path(root)/'work/autonomous/operator_controls.json'
    if not path.exists():return {**DEFAULT,'channels':dict(DEFAULT['channels'])}
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        if set(value)-set(DEFAULT):raise ValueError()
        if any(type(value.get(k,DEFAULT[k])) is not bool for k in ('paused','auto_publish')):raise ValueError()
        channels=value.get('channels',{})
        if not isinstance(channels,dict) or set(channels)-set(CHANNELS) or any(type(v) is not bool for v in channels.values()):raise ValueError()
        return {**DEFAULT,**value,'channels':{**DEFAULT['channels'],**channels}}
    except (OSError,ValueError,TypeError):
        return {'paused':True,'auto_publish':False,'channels':dict.fromkeys(CHANNELS,False)}

def save(root,value):
    if set(value)!=set(DEFAULT) or any(type(value[k]) is not bool for k in ('paused','auto_publish')):
        raise ValueError('INVALID_OPERATOR_SETTINGS')
    if set(value['channels'])!=set(CHANNELS) or any(type(v) is not bool for v in value['channels'].values()):raise ValueError('INVALID_CHANNEL_SETTINGS')
    write_json(pathlib.Path(root)/'work/autonomous/operator_controls.json',value)
