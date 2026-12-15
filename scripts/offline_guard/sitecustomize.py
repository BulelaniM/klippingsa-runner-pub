"""Inherited by every Python child in the guarded verification campaign."""
import os
import socket
import subprocess

if os.environ.get('SA_BOT_OFFLINE_TESTS') == '1':
    _connect = socket.socket.connect
    _connect_ex = socket.socket.connect_ex
    _resolve = socket.getaddrinfo
    def _local(host):
        return str(host).lower() in {'127.0.0.1','::1','localhost'}
    def connect(self,address):
        if isinstance(address,tuple) and not _local(address[0]):
            raise RuntimeError('OFFLINE_GUARD_EXTERNAL_NETWORK_REFUSED')
        return _connect(self,address)
    def connect_ex(self,address):
        if isinstance(address,tuple) and not _local(address[0]):
            raise RuntimeError('OFFLINE_GUARD_EXTERNAL_NETWORK_REFUSED')
        return _connect_ex(self,address)
    def resolve(host,*args,**kwargs):
        if not _local(host):
            raise OSError('OFFLINE_GUARD_EXTERNAL_DNS_REFUSED')
        return _resolve(host,*args,**kwargs)
    socket.socket.connect=connect
    socket.socket.connect_ex=connect_ex
    socket.getaddrinfo=resolve
    _popen=subprocess.Popen
    def _check_args(args):
        values=[str(x) for x in args] if isinstance(args,(list,tuple)) else [str(args)]
        lower=' '.join(values).lower()
        executable=os.path.basename(values[0]).lower()
        if executable in {'powershell','powershell.exe','pwsh','pwsh.exe','taskkill','taskkill.exe','schtasks','schtasks.exe','curl','curl.exe','yt-dlp','yt-dlp.exe'}:
            # --version is a local dependency check only.
            if executable not in {'yt-dlp','yt-dlp.exe'} or values[1:]!=['--version']:
                raise RuntimeError('OFFLINE_GUARD_EXTERNAL_PROCESS_REFUSED')
        if any(x.startswith(('http://','https://')) for x in values):
            raise RuntimeError('OFFLINE_GUARD_REMOTE_MEDIA_REFUSED')
        for i,value in enumerate(values):
            if os.path.basename(value).lower() in {'bot.py','bot_editorial_pro.py'}:
                if i+1==len(values) or values[i+1] in {'run','watch','auth','upload','models','voice','stock-watch'}:
                    raise RuntimeError('OFFLINE_GUARD_LIVE_BOT_COMMAND_REFUSED')
    class GuardedPopen(_popen):
        def __init__(self,args,*pargs,**kwargs):
            _check_args(args)
            super().__init__(args,*pargs,**kwargs)
    subprocess.Popen=GuardedPopen
