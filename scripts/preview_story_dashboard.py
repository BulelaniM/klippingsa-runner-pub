"""Read-only, clearly labelled synthetic desktop preview; no production actions."""
import json
import pathlib
import sys
import tkinter as tk
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from dashboard import Dashboard
from newsroom.common import write_json
from sources.story_pipeline import StoryPipeline
from sources.story_config import FLAGS
from sources.claim_assessment import assess,wording
from sources.provenance import build_graph

def main():
    path=pathlib.Path(__file__).resolve().parents[1]/'reports/story_pipeline_v2/desktop_preview'
    write_json(path/'config/story_research.json',dict.fromkeys(FLAGS,True))
    (path/'out').mkdir(parents=True,exist_ok=True)
    text='Acme Holdings is accused of corruption in a fictional tender.'
    d={'topic_id':'preview_child','title':'OFFLINE DEMO — Allegations explained','story_research_version':2,'target_channel':'the_paper_trail',
       'sources':[{'source_id':'R1','url':'https://example.org/offline-fixture','outlet':'Fictional fixture source',
           'article_excerpt':text,'verified_article_body':True,'published_at':'2026-10-28T08:00:00Z'}],
       'claims':[{'claim_id':'C1','text':text,'source_ids':['R1'],'state':'alleged','attribution':'Fictional fixture source',
           'right_of_reply':{'response':'The fictional company denies wrongdoing.'}}],
       'entities':[{'name':'Acme Holdings','type':'company','public_status':'private'}],
       'denials':[],'contradictions':[],'story_opportunity_map':[]}
    d['claims']=assess(d);d['provenance_graph']=build_graph(d['sources'])
    d['beats']=[{'beat_id':'B001','text':wording(d['claims'][0])}]
    write_json(path/'dossiers/preview_child.json',d)
    pipeline=StoryPipeline(path)
    pipeline.save('preview','OFFLINE DEMO — Fictional allegation','Selected',
        {'outcome':'SELECTED','dossier':d,'dossiers':['preview_child'],'reason':'SYNTHETIC_INTERFACE_PREVIEW'},'SYNTHETIC_INTERFACE_PREVIEW')
    window=tk.Tk();window.withdraw();app=Dashboard(window,path)
    window.title('Research interface preview — SYNTHETIC DATA')
    for button in app.buttons:button.configure(state='disabled')
    app.command=lambda operation:None
    window.deiconify();window.mainloop()

if __name__=='__main__':main()
