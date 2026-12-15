"""Windows Schannel verification for servers needing OS chain discovery.

Retains hostname/CA/revocation verification, public-IP pinning, response limits
and the surrounding SafeFetcher's robots, pacing and redirect validation.
"""
import os
import pathlib
import subprocess
import tempfile
import urllib.parse
from sources.http_safe import FetchRefused,USER_AGENT


class WindowsTLS:
    def __init__(self,root,run=subprocess.run):
        self.root=pathlib.Path(root).resolve();self.run=run
        self.exe=pathlib.Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/curl.exe'

    def __call__(self,url,address,timeout,cap):
        parsed=urllib.parse.urlsplit(url)
        if os.name!='nt' or parsed.scheme!='https' or parsed.username or parsed.password:raise FetchRefused('verified_windows_https_required')
        # The caller already resolved and rejected private/loopback addresses.
        import ipaddress
        ip=ipaddress.ip_address(address)
        if not ip.is_global:raise FetchRefused('non_public_address')
        pinned='['+str(ip)+']' if ip.version==6 else str(ip)
        directory=self.root/'work/research/schannel';directory.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            folder=pathlib.Path(temporary);body=folder/'body';headers=folder/'headers'
            command=[str(self.exe),'--silent','--show-error','--noproxy','*','--proto','=https',
                '--connect-timeout',str(min(10,timeout)),'--max-time',str(timeout),'--max-filesize',str(cap),
                '--resolve',f'{parsed.hostname}:{parsed.port or 443}:{pinned}',
                '--user-agent',USER_AGENT,'--header','Accept-Encoding: identity',
                '--dump-header',str(headers),'--output',str(body),url]
            # Deliberately no -k/--insecure, redirect following, cookies or auth.
            result=self.run(command,capture_output=True,timeout=timeout+2,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:raise FetchRefused('schannel_verified_transport_failed_'+str(result.returncode))
            raw=headers.read_text(encoding='iso-8859-1').replace('\r\n','\n').strip().split('\n\n')[-1].splitlines()
            status=int(raw[0].split()[1]);metadata={k.strip().lower():v.strip() for line in raw[1:] if ':' in line for k,v in [line.split(':',1)]}
            content=body.read_bytes()
            if len(content)>cap:raise FetchRefused('response_size_limit')
            return status,metadata,content
