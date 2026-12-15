"""Best-effort Python-process transport interlock; never a network sandbox.

Loaded automatically by Python when this directory is present on PYTHONPATH.
Blocks paid Gemini endpoint traffic and write operations to YouTube APIs.
Arbitrary native executables, subprocesses with modified env, and credentials
stored on disk can bypass it. Use independent credential/account controls.
"""
import http.client
from urllib.parse import urlsplit

_ORIG_HTTP_REQUEST = http.client.HTTPConnection.request

def _disallowed(host, method, path):
    host = str(host or '').lower().split(':',1)[0]
    meth = str(method or '').upper()
    path = str(path or '').lower()
    if host.endswith('generativelanguage.googleapis.com') or host.endswith('aiplatform.googleapis.com'):
        return True
    youtube_api = (host in ('youtube.googleapis.com', 'www.googleapis.com', 'content-youtube.googleapis.com'))
    if youtube_api and meth in ('POST', 'PUT','PATCH','DELETE') and (
        host != 'www.googleapis.com' or '/youtube/' in path or '/upload/' in path):
        return True
    return False

def _guarded_request(self, method, url, body=None, headers={}, *, encode_chunked=False):
    host = getattr(self,'host','')
    parsed = urlsplit(str(url))
    if parsed.hostname: host=parsed.hostname
    if _disallowed(host,method,parsed.path):
        raise PermissionError('PAID_GEMINI_OR_YOUTUBE_WRITE_NETWORK_DENIED')
    return _ORIG_HTTP_REQUEST(self,method,url,body,headers,encode_chunked=encode_chunked)

http.client.HTTPConnection.request = _guarded_request
