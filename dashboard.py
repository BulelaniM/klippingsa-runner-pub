"""SA Viral Bot desktop control, using the installed Windows scheduler."""
import argparse
import datetime as dt
import logging
import os
import pathlib
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import ttk,messagebox
import webbrowser
import json
import dashboard_backend as backend
from notification_copy import NAMES,REASONS

BG='#101820';PANEL='#192630';INK='#eef4f5';MUTED='#a2b5bf';ACCENT='#65d6ad'

def clock(value):
    if not value:return 'Not recorded'
    try:return dt.datetime.fromtimestamp(value,dt.timezone(dt.timedelta(hours=2))).strftime('%d %b, %H:%M SAST')
    except (ValueError,TypeError):return 'Not recorded'

class Dashboard:
    def __init__(self,root,path):
        self.root=root;self.path=path;self.events=queue.Queue();self.pending=False;self.task_data=[];self.task_time=0;self.video_urls={};self.scheduler_error=False
        root.title('SA Viral Bot Control â€” Live');root.geometry('1100x780');root.minsize(960,680);root.configure(bg=BG)
        style=ttk.Style(root);style.theme_use('clam')
        style.configure('.',font=('Segoe UI',10),background=BG,foreground=INK)
        style.configure('TFrame',background=BG);style.configure('TLabel',background=BG,foreground=INK)
        style.configure('Muted.TLabel',foreground=MUTED);style.configure('Title.TLabel',font=('Segoe UI Semibold',25))
        style.configure('Card.TFrame',background=PANEL);style.configure('Card.TLabel',background=PANEL)
        style.configure('Number.TLabel',background=PANEL,font=('Segoe UI Semibold',22))
        style.configure('TButton',padding=(15,10),background='#2b414e',foreground=INK,borderwidth=0)
        style.map('TButton',background=[('active','#3c5664')]);style.configure('Start.TButton',background=ACCENT,foreground=BG)
        style.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=INK,rowheight=34,borderwidth=0)
        style.configure('Treeview.Heading',background='#283e4b',foreground=INK,padding=9)
        style.map('Treeview',background=[('selected','#32685c')]);style.configure('TNotebook',borderwidth=0)
        style.configure('TNotebook.Tab',padding=(20,12),background=PANEL,foreground=MUTED)
        style.map('TNotebook.Tab',background=[('selected','#2b414e')],foreground=[('selected',INK)])
        style.configure('TCheckbutton',background=BG,foreground=INK)
        wrapper=ttk.Frame(root,padding=26);wrapper.pack(fill='both',expand=True)
        header=ttk.Frame(wrapper);header.pack(fill='x')
        ttk.Label(header,text='SA VIRAL BOT',style='Muted.TLabel').pack(anchor='w')
        ttk.Label(header,text='Production control',style='Title.TLabel').pack(anchor='w',pady=(5,3))
        ttk.Label(header,text='Your channels, work queues and publishing â€” in one place.',style='Muted.TLabel').pack(anchor='w')
        controls=ttk.Frame(wrapper);controls.pack(fill='x',pady=18)
        self.buttons=[]
        for text,operation,style_name in [('Start bot','start','Start.TButton'),('Stop safely','stop','TButton'),('Run now','run_now','TButton')]:
            button=ttk.Button(controls,text=text,style=style_name,command=lambda op=operation:self.command(op));button.pack(side='left',padx=(0,10));self.buttons.append(button)
        ttk.Button(controls,text='Open output folder',command=lambda:os.startfile(str(self.path/'out'))).pack(side='right')
        self.banner=tk.StringVar(value='Reading production statusâ€¦');ttk.Label(wrapper,textvariable=self.banner,wraplength=1000).pack(anchor='w',pady=(0,12))
        notebook=ttk.Notebook(wrapper);notebook.pack(fill='both',expand=True)
        overview=ttk.Frame(notebook,padding=16);jobs=ttk.Frame(notebook,padding=12);settings=ttk.Frame(notebook,padding=20);notices=ttk.Frame(notebook,padding=12)
        video_tab=ttk.Frame(notebook,padding=16)
        for frame,name in [(overview,'Overview'),(jobs,'Stories & holds'),(video_tab,'Videos'),(settings,'Settings'),(notices,'Notifications')]:notebook.add(frame,text=name)
        self.clipper_tab=None
        self.clipper_manifest_path=None
        self.clipper_manifest_data={}
        self.clipper_records={}
        if os.environ.get('ENABLE_CLIPPER','').strip().lower() in {'1','true','yes','on'}:
            self.clipper_tab=ttk.Frame(notebook,padding=16)
            notebook.add(self.clipper_tab,text='Clipper')
            self.build_clipper_panel(self.clipper_tab)
        self.research=None;self.research_records={}
        from sources.story_config import load as story_configuration
        if story_configuration(path)['ENABLE_STORY_LED_RESEARCH']:
            research=ttk.Frame(notebook,padding=12);notebook.add(research,text='Research')
            self.research=self.table(research,('Story','Stage','Reason'),(440,180,300),height=4)
            self.inspector=tk.Text(research,height=10,wrap='word',bg=PANEL,fg=INK,font=('Segoe UI',10))
            self.inspector.pack(fill='both',expand=True,pady=8);self.inspector.configure(state='disabled')
            self.research.bind('<<TreeviewSelect>>',self.inspect_story)
            ttk.Label(research,text='Publishing follows the configured privacy mode after source and QC checks.',style='Muted.TLabel').pack(anchor='w')
        cards=ttk.Frame(overview);cards.pack(fill='x');self.cards={}
        for index,(key,title) in enumerate([('state','BOT STATUS'),('ready','UPLOADED VIDEOS'),('waiting','WAITING STORIES')]):
            card=ttk.Frame(cards,style='Card.TFrame',padding=18);card.grid(row=0,column=index,sticky='nsew',padx=(0,10));cards.columnconfigure(index,weight=1)
            ttk.Label(card,text=title,style='Card.TLabel').pack(anchor='w');var=tk.StringVar(value='â€”');label=ttk.Label(card,textvariable=var,style='Number.TLabel');label.pack(anchor='w',pady=8);self.cards[key]=var
            if key=='state':self.status_label=label
        self.details=tk.StringVar();ttk.Label(overview,textvariable=self.details,justify='left',style='Muted.TLabel',wraplength=950).pack(anchor='w',pady=18)
        ttk.Label(overview,text='Channel queues',font=('Segoe UI Semibold',13)).pack(anchor='w',pady=(0,8))
        self.channels=self.table(overview,('Channel','Queue','Publishing'),(220,230,400),height=3)
        ttk.Label(video_tab,text='Public videos  Â·  Double-click to watch',font=('Segoe UI Semibold',13)).pack(anchor='w',pady=(0,12))
        self.videos=self.table(video_tab,('Channel','Video'),(220,600),height=6);self.videos.bind('<Double-1>',self.open_video)
        ttk.Label(jobs,text='A successful scheduler run does not mean every story has finished.',style='Muted.TLabel').pack(anchor='w',pady=(0,10))
        self.jobs=self.table(jobs,('Channel','Story','Stage','What it means'),(130,320,150,320),height=12)
        self.add_detail(jobs,self.jobs,'Select a story to read its full title and explanation.')
        self.auto=tk.BooleanVar();self.enabled={key:tk.BooleanVar() for key in NAMES}
        ttk.Label(settings,text='Publishing',font=('Segoe UI Semibold',15)).pack(anchor='w')
        ttk.Checkbutton(settings,text='Publish finished, approved videos automatically',variable=self.auto).pack(anchor='w',pady=12)
        ttk.Label(settings,text='Switch off to keep new uploads Private. Existing public videos stay public.',style='Muted.TLabel').pack(anchor='w')
        ttk.Label(settings,text='Channel queues',font=('Segoe UI Semibold',15)).pack(anchor='w',pady=(16,6))
        for key,var in self.enabled.items():ttk.Checkbutton(settings,text=NAMES[key],variable=var).pack(anchor='w',pady=4)
        save_button=ttk.Button(settings,text='Save settings',command=self.save_settings);save_button.pack(anchor='w',pady=12);self.buttons.append(save_button)
        ttk.Label(settings,text='Protected limits: $27 cumulative Runpod spending Â· $3 reserve.\nSource checks, channel identity, QC and financial limits cannot be disabled here.\nClosing this dashboard leaves the scheduled bot running. The PC must remain awake and logged in.',style='Muted.TLabel',wraplength=900).pack(anchor='w',pady=12)
        self.notifications=self.table(notices,('Notification','Explanation','Delivery'),(240,600,90),height=13)
        self.add_detail(notices,self.notifications,'Select a notification to read the complete explanation.')
        self.footer=tk.StringVar(value='Refreshing locally; this dashboard makes no model or GPU requests.')
        ttk.Label(wrapper,textvariable=self.footer,style='Muted.TLabel').pack(anchor='w',pady=(12,0))
        self.initial_settings=False;self.refresh();self.poll()

    def table(self,parent,columns,widths,height):
        container=ttk.Frame(parent);container.pack(fill='both',expand=True)
        tree=ttk.Treeview(container,columns=columns,show='headings',height=height)
        for name,width in zip(columns,widths):tree.heading(name,text=name);tree.column(name,width=width,minwidth=70)
        scroll=ttk.Scrollbar(container,orient='vertical',command=tree.yview);tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y');return tree

    def build_clipper_panel(self,parent):
        from tkinter import filedialog
        top=ttk.Frame(parent);top.pack(fill='x',pady=(0,10))
        self.clipper_path_var=tk.StringVar(value='')
        ttk.Entry(top,textvariable=self.clipper_path_var).pack(side='left',fill='x',expand=True,padx=(0,8))
        ttk.Button(top,text='Choose manifest',command=self.choose_clipper_manifest).pack(side='left')
        ttk.Button(top,text='Load',command=self.load_clipper_manifest).pack(side='left',padx=(8,0))
        self.clipper_tree=self.table(parent,('File','Score','Reasons','Risk flags','Rights basis','Human review'),
                                     (190,70,360,180,120,120),height=8)
        actions=ttk.Frame(parent);actions.pack(fill='x',pady=(10,0))
        ttk.Button(actions,text='Approve',command=self.approve_clipper_selection).pack(side='left',padx=(0,8))
        ttk.Button(actions,text='Reject',command=self.reject_clipper_selection).pack(side='left')
        self.clipper_status=tk.StringVar(value='Choose a clipper manifest to review its clips.')
        ttk.Label(parent,textvariable=self.clipper_status,style='Muted.TLabel',wraplength=950).pack(anchor='w',pady=(10,0))

    def choose_clipper_manifest(self):
        from tkinter import filedialog
        selected=filedialog.askopenfilename(title='Choose Clipper manifest',filetypes=[('Manifest','manifest.json'),('JSON','*.json')])
        if selected:
            self.clipper_path_var.set(selected)
            self.load_clipper_manifest()

    def load_clipper_manifest(self):
        try:
            path=pathlib.Path(self.clipper_path_var.get()).expanduser().resolve(strict=True)
            data=json.loads(path.read_text(encoding='utf-8'))
            clips=data.get('clips')
            if not isinstance(clips,list):raise ValueError('manifest clips must be a list')
            self.clipper_manifest_path=path
            self.clipper_manifest_data=data
            self.clipper_tree.delete(*self.clipper_tree.get_children())
            self.clipper_records={}
            for index,clip in enumerate(clips):
                if not isinstance(clip,dict):continue
                iid=str(index)
                filename=pathlib.Path(str(clip.get('file') or clip.get('path') or '')).name or '(missing file)'
                reasons='; '.join(str(x) for x in clip.get('reasons',[]))
                flags=', '.join(str(x) for x in clip.get('risk_flags',[]))
                self.clipper_tree.insert('', 'end', iid=iid, values=(filename,clip.get('final_score',''),reasons,flags,
                    clip.get('rights_basis',''),bool(clip.get('needs_human_review',False))))
                self.clipper_records[iid]=clip
            self.clipper_status.set(f"Loaded {len(self.clipper_records)} clips from {path}")
        except Exception as exc:
            self.clipper_status.set('Could not load manifest: '+str(exc))
            messagebox.showerror('Clipper manifest',str(exc))

    def approve_clipper_selection(self):
        selected=self.clipper_tree.selection()
        if not selected or self.clipper_manifest_path is None:
            self.clipper_status.set('Select a clip from a loaded manifest first.')
            return
        clip=self.clipper_records[selected[0]]
        payload={key:value for key,value in self.clipper_manifest_data.items() if key!='clips'}
        payload['clips']=[clip]
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',suffix='.json',prefix='.clipper_review_',
                                             dir=str(self.clipper_manifest_path.parent),delete=False) as handle:
                json.dump(payload,handle,ensure_ascii=False,indent=2)
                temporary=pathlib.Path(handle.name)
            from clipper.integration import enqueue_for_review
            queued=enqueue_for_review(str(temporary))
            self.clipper_status.set(f'Queued {queued} selected clip(s) for Private review.')
        except Exception as exc:
            self.clipper_status.set('Queue unavailable: '+str(exc))
            messagebox.showerror('Clipper review queue',str(exc))
        finally:
            if temporary is not None:
                try:temporary.unlink(missing_ok=True)
                except OSError:logging.exception('Could not remove temporary Clipper approval manifest')

    def reject_clipper_selection(self):
        selected=self.clipper_tree.selection()
        if not selected:
            self.clipper_status.set('Select a clip from a loaded manifest first.')
            return
        clip=self.clipper_records[selected[0]]
        filename=pathlib.Path(str(clip.get('file') or clip.get('path') or '')).name
        logging.info('Clipper clip rejected: %s',filename)
        self.clipper_status.set('Rejected '+filename+' (logged only; no manifest or queue change).')

    def add_detail(self,parent,tree,prompt):
        detail=tk.Text(parent,height=5,wrap='word',bg=PANEL,fg=INK,font=('Segoe UI',10),relief='flat',padx=12,pady=10)
        detail.pack(fill='x',pady=(10,0));detail.insert('1.0',prompt);detail.configure(state='disabled')
        def show(event):
            selected=tree.selection()
            if not selected:return
            text='\n'.join(str(v) for v in tree.item(selected[0],'values'))
            detail.configure(state='normal');detail.delete('1.0','end');detail.insert('1.0',text);detail.configure(state='disabled')
        tree.bind('<<TreeviewSelect>>',show)

    def background(self,kind,fn):
        def work():
            try:self.events.put((kind,fn(),None))
            except Exception as exc:self.events.put((kind,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def refresh(self):
        if not self.pending:
            self.pending=True
            def work():
                import time
                data=backend.snapshot(self.path)
                if time.monotonic()-self.task_time>30:
                    try:self.task_data=backend.tasks();self.task_time=time.monotonic();self.scheduler_error=False
                    except Exception:self.scheduler_error=True
                data['tasks']=self.task_data;data['scheduler_error']=self.scheduler_error;return data
            self.background('refresh',work)
        self.root.after(10000,self.refresh)

    def command(self,operation):
        self.busy(True);self.banner.set('Applying '+operation.replace('_',' ')+'â€¦')
        self.background('action',lambda:backend.action(self.path,operation))

    def save_settings(self):
        auto=self.auto.get();channels={k:v.get() for k,v in self.enabled.items()};self.busy(True)
        self.background('action',lambda:backend.settings(self.path,auto,channels))

    def busy(self,value):
        for button in self.buttons:button.configure(state='disabled' if value else 'normal')

    def poll(self):
        try:
            while True:
                kind,data,error=self.events.get_nowait()
                if kind=='refresh':
                    self.pending=False
                    if not error:self.render(data)
                    else:self.footer.set('Status read failed: '+error)
                else:
                    self.busy(False);self.banner.set(error or data)
                    if error:messagebox.showerror('Bot control',error)
                    self.task_time=0;self.background('refresh',lambda:{**backend.snapshot(self.path),'tasks':backend.tasks()})
        except queue.Empty:pass
        self.root.after(150,self.poll)

    def fill(self,tree,rows):
        tree.delete(*tree.get_children())
        for row in rows:tree.insert('','end',values=row)

    def render(self,data):
        if self.research is not None:
            self.fill(self.research,[(s['title'],s['stage'],s['reason'].replace('_',' ').capitalize()) for s in data.get('stories',[])])
            self.research_records={item:s for item,s in zip(self.research.get_children(),data.get('stories',[]))}
            self.research_budget=data.get('research_budget',[])
        controls=data['controls'];health=data['health'];tasks=data.get('tasks',[])
        running=any(t['name']=='sa_viral_bot' and t['state']=='Running' for t in tasks)
        waiting=sum(r['count'] for r in data['counts'] if r['state'].startswith(('BLOCKED','DEFERRED','FAILED')));self.cards['waiting'].set(str(waiting))
        status=backend.operating_status(controls,health,tasks,waiting,data.get('scheduler_error',False))
        self.cards['state'].set(status['label']);self.status_label.configure(foreground=status['color']);self.cards['ready'].set(str(len(data['videos'])))
        self.banner.set(status['message'])
        main=next((t for t in tasks if t['name']=='sa_viral_bot'),{})
        self.details.set('Last completed run: '+clock(health.get('last_success_at'))+'\nNext scheduled run: '+str(main.get('next','Unavailable'))+'\nNotifications: separate monitor every 5 minutes. Production controller: every 15 minutes.\nSpending limits: $27 total ceiling, including provider storage; $3 protected reserve.')
        if data.get('failovers'):
            self.details.set(self.details.get()+'\n'+ '\n'.join('Narration '+v['job'][:8]+' / episode '+v.get('episode_id','pending')[:8]+': '+v.get('status','Recovery')+
                ' Â· Pod '+v.get('replacement_pod',v.get('original_pod','pending'))+' Â· recovery tries '+str(v.get('recovery_attempts',0))+
                ' Â· '+v.get('blocker','')+' Â· next '+clock(v.get('retry_not_before')) for v in data['failovers'][-3:]))
        self.fill(self.channels,[(NAMES[k],'Enabled' if v.get('enabled') and controls['channels'][k] else 'Paused / unavailable',
            'Public after checks' if controls['auto_publish'] else 'Keep new uploads Private') for k,v in data['channels'].items()])
        self.fill(self.jobs,[(NAMES.get(j['channel'],j['channel']),j['title'],j['state'].replace('_',' ').title(),
            'Needs a suitable source clip' if j['reason']=='SOURCE_AUDIO_HIGHLIGHT_REQUIRED' else REASONS.get(j['state'],('',j['reason'].replace('_',' ').capitalize(),''))[1]) for j in data['jobs']])
        self.fill(self.videos,[(next((NAMES[k] for k,v in data['channels'].items() if v.get('youtube_channel_id')==r.get('channel_id')),'Channel'),r['video_id']) for r in data['videos']])
        self.video_urls={item:r['url'] for item,r in zip(self.videos.get_children(),data['videos'])}
        self.fill(self.notifications,[(n['title'],n['body'],'Sent' if n['state']=='sent' else 'Waiting to send') for n in data['notices']])
        if not self.initial_settings:
            self.auto.set(controls['auto_publish'])
            for key,var in self.enabled.items():var.set(controls['channels'][key])
            self.initial_settings=True
        self.footer.set('Updated '+dt.datetime.now().strftime('%H:%M:%S')+'  Â·  Local status only; no GPU or model requests.'+(' Scheduler status unavailable.' if data.get('scheduler_error') else ''))

    def open_video(self,event):
        selected=self.videos.selection()
        if selected and selected[0] in self.video_urls:webbrowser.open(self.video_urls[selected[0]])

    def inspect_story(self,event):
        selected=self.research.selection()
        if not selected:return
        record=self.research_records[selected[0]];body=json.loads(record['body'])
        self.inspected_story=record['id'];self.inspected_body=record['body']
        from newsroom.common import digest
        self.inspected_dossiers={key:digest(value) for key,value in record.get('review_dossiers',{}).items()}
        self.inspector.configure(state='normal');self.inspector.delete('1.0','end');self.inspector.insert('1.0',backend.research_inspector(record,self.research_budget))
        self.inspector.configure(state='disabled')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',default=r'C:\Users\Bulel\sa_viral_bot');args=parser.parse_args()
    window=tk.Tk();Dashboard(window,pathlib.Path(args.root));window.mainloop()
