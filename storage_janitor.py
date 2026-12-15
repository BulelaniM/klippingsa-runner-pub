"""Dry-run first, file-only reversible quarantine under development work/temp."""
import datetime as dt
import json
import os
import pathlib
import stat
from newsroom.common import scoped,file_sha,write_json,digest

PROTECTED={'asset_vault','dossiers','evidence','backups','incremental_backups','reports','diagnostics','masters'}

def _no_links(root,raw):
    from newsroom.common import guard_write
    guard_write(root)
    root=pathlib.Path(root).resolve();path=pathlib.Path(raw)
    path=root/path if not path.is_absolute() else path
    path.absolute().relative_to(root)
    while path!=root:
        if path.exists() or path.is_symlink():
            st=path.lstat()
            if path.is_symlink() or getattr(st,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024):raise ValueError('LINK_OR_REPARSE_POINT_REFUSED')
        path=path.parent

def candidates(root,job,*,now=None):
    root=pathlib.Path(root).resolve();now=now or dt.datetime.now(dt.timezone.utc)
    if root==pathlib.Path(r'C:\Users\Bulel\sa_viral_bot').resolve():raise ValueError('PRODUCTION_JANITOR_REFUSED')
    if (job.get('verified_complete') is not True or job.get('receipt_verified') is not True or job.get('active_lease') is not False
            or job.get('source_metadata_retained') is not True):return []
    threshold=job.get('free_disk_threshold_bytes')
    if threshold is not None:
        import shutil
        if type(threshold) is not int or threshold<0:return []
        if shutil.disk_usage(root).free>=threshold:return []
    try:
        age=(now-dt.datetime.fromisoformat(job['completed_at'].replace('Z','+00:00'))).total_seconds()
        master=scoped(root,job['master_path'])
        if age<72*3600 or file_sha(master)!=job.get('master_sha256'):return []
    except (ValueError,OSError,KeyError,TypeError):return []
    rows=[]
    for entry in job.get('temporary_files',[]):
        try:
            _no_links(root,entry['path'])
            path=scoped(root,entry['path']);path.relative_to(root/'work/temp')
            if any(p in PROTECTED for p in path.parts) or path in [scoped(root,p) for p in job.get('keep',[])]:continue
            chain=[path]+list(path.parents)
            if any(p.is_symlink() or (getattr(p.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024)) for p in chain if p!=root.parent):continue
            if not path.is_file() or path.stat().st_nlink>1 or file_sha(path)!=entry['sha256']:continue
            rows.append({'path':str(path),'sha256':entry['sha256'],'bytes':path.stat().st_size})
        except (ValueError,OSError,KeyError):continue
    return rows

def quarantine(root,rows,*,enabled=False,job=None):
    if not enabled:return {'dry_run':True,'candidates':rows,'moved':[]}
    eligible=candidates(root,job or {})
    if {(r['path'],r['sha256']) for r in rows}!={(r['path'],r['sha256']) for r in eligible}:raise ValueError('COMPLETED_JOB_ELIGIBILITY_REQUIRED')
    root=pathlib.Path(root).resolve();raw_directory=root/'work/quarantine'/digest(rows)[:20]
    _no_links(root,raw_directory);directory=scoped(root,raw_directory);directory.mkdir(parents=True,exist_ok=True)
    manifest=[]
    for i,row in enumerate(rows):
        _no_links(root,row['path'])
        path=scoped(root,row['path']);path.relative_to(root/'work/temp')
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink>1 or file_sha(path)!=row['sha256']:raise ValueError('QUARANTINE_RECHECK_FAILED')
        target=directory/f'{i}_{path.name}';target.resolve().relative_to(directory.resolve())
        record={'original':str(path),'quarantined':str(target),'sha256':row['sha256'],'status':'move_pending'}
        manifest.append(record);write_json(directory/'restore_manifest.json',manifest)
        path.replace(target);record['status']='quarantined';write_json(directory/'restore_manifest.json',manifest)
    return {'dry_run':False,'moved':manifest,'manifest':str(directory/'restore_manifest.json'),'irreversible_purge_supported':False}

def restore(root,manifest):
    root=pathlib.Path(root).resolve();path=scoped(root,manifest);path.relative_to(root/'work/quarantine')
    rows=json.loads(path.read_text());restored=[]
    for row in rows:
        _no_links(root,row['quarantined']);_no_links(root,row['original'])
        source=scoped(root,row['quarantined']);source.relative_to(root/'work/quarantine')
        target=scoped(root,row['original']);target.relative_to(root/'work/temp')
        if not source.exists() and target.exists() and file_sha(target)==row['sha256']:continue
        if target.exists() or file_sha(source)!=row['sha256']:raise ValueError('RESTORE_RECHECK_FAILED')
        target.parent.mkdir(parents=True,exist_ok=True);source.replace(target);restored.append(str(target))
    return restored
