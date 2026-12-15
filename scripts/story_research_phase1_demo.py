"""Offline Phase 1 smoke demo; uses temporary SQLite, no real providers."""
import argparse
import datetime as dt
import json
import pathlib
import sys
import tempfile

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from sources.search_router import SearchRouter,ORDER
from sources.editorial_value import editorial_value_score

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=pathlib.Path)
    args=parser.parse_args();now=dt.datetime(2026,10,28,12,tzinfo=dt.timezone.utc).timestamp()
    calls=[]
    lead={'url':'https://example.org/official-fixture','title':'South Africa High Court finding: Acme Holdings R25 million tax audit',
          'snippet':'Synthetic fixture only; no real allegation. SARS budget statement on 28 October.',
          'published_at':'2026-10-28T12:00:00Z'}
    def provider(name):
        def search(query,purpose,stage):
            calls.append(name);return [lead] if name=='serpapi' else []
        return search
    with tempfile.TemporaryDirectory(prefix='sa_story_phase1_') as temp:
        providers={name:provider(name) for name in ORDER}
        r=SearchRouter(temp,overrides={'ENABLE_STORY_LED_RESEARCH':True},providers=providers,clock=lambda:now)
        purpose={'story_id':'synthetic_story','channel':'the_paper_trail','critical_primary_gap':True,
                 'zero_cost_exhausted':True,'reason':'MISSING_OFFICIAL_RECORD'}
        items=r.search('fixture court finding correction',purpose,'D');first=list(r.last_report)
        calls_before=len(calls)
        restarted=SearchRouter(temp,overrides={'ENABLE_STORY_LED_RESEARCH':True},providers=providers,clock=lambda:now)
        assert restarted.search('fixture court finding correction',purpose,'D')==items
        report={'status':'OFFLINE_DEMO_PASS','real_provider_calls':0,'provider_fixture_order':calls,
                'search_report':first,'restart_extra_provider_calls':len(calls)-calls_before,
                'persisted_budget':restarted.state.report()['counters'],
                'editorial_value_score':editorial_value_score(items,now),
                'uploads':0,'model_calls':0,'gpu_requests':0}
    output=json.dumps(report,indent=2)
    if args.output:
        from newsroom.common import guard_write
        path=guard_write(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(output,encoding='utf-8')
    print(output)
    return 0

if __name__=='__main__':raise SystemExit(main())
