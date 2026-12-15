"""No-cost admission for isolated KlippingSA ephemeral compute jobs."""
from datetime import datetime,timezone
import math
import os

PRICES={'cpu_core_second':.0000131,'gib_second':.00000222,'T4_second':.000164}


def _expected_workspace():
    override=os.environ.get('SA_BOT_KLIPPINGSA_MODAL_WORKSPACE','').strip()
    workspace=override or 'klipza5'
    if workspace.casefold()=='bulelani59':
        raise ValueError('Paper Trail Modal workspace is forbidden for KlippingSA')
    return workspace


def admit(*,channel,provider,snapshot,seconds,cpu=4,memory_gib=8,gpu=None,discovery=False):
    if channel!='klippingsa' or provider!='modal':raise ValueError('Unknown or mismatched channel/provider')
    expected=_expected_workspace()
    if snapshot.get('workspace')!=expected or snapshot.get('spend_limit_usd')!=0 or snapshot.get('spend_limit_saved_and_verified') is not True:
        raise ValueError('A verified isolated workspace and zero cash spend limit are required')
    if (snapshot.get('verification_method')!='Observed authenticated Modal billing UI'
            or snapshot.get('total_spend_usd')!=0 or snapshot.get('charges_usd')!=0
            or snapshot.get('persistent_storage_authorized') is not False):
        raise ValueError('Observed no-cash billing and ephemeral-only storage admission required')
    timestamp=datetime.fromisoformat(snapshot['verified_at_utc'].replace('Z','+00:00'))
    age=(datetime.now(timezone.utc)-timestamp).total_seconds()
    if not 0<=age<=900:raise ValueError('Provider admission needs fresh observed billing data')
    if not all(not isinstance(v,bool) and isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in (seconds,cpu,memory_gib)):
        raise ValueError('Finite positive resource limits required')
    if seconds>900 or cpu>4 or memory_gib>16 or gpu not in (None,'T4'):
        raise ValueError('Resource request exceeds the bounded owner-voice policy')
    if discovery and seconds>30:raise ValueError('Hardware discovery exceeds thirty seconds')
    estimate=seconds*(cpu*PRICES['cpu_core_second']+memory_gib*PRICES['gib_second']+(PRICES['T4_second'] if gpu else 0))
    reserve=max(.05,estimate*2+.03)
    credits=float(snapshot.get('remaining_credits_usd',0))
    if not math.isfinite(credits) or reserve>.50 or credits<reserve:
        raise ValueError('Insufficient included credits; paid usage is not authorized')
    return {'status':'ADMIT_INCLUDED_CREDITS','channel':channel,'provider':provider,'workspace':expected,
        'gpu':gpu,'seconds_limit':seconds,'cpu_limit':cpu,'memory_gib':memory_gib,
        'estimated_compute_usd':round(estimate,6),'reserved_free_credits_usd':round(reserve,6),
        'prices':PRICES,'pricing_source':'https://modal.com/pricing','paid_usage_authorized':False,
        'persistent_storage_allowed':False,'retries':0,'maximum_containers':1}
