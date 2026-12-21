"""Resumable digest-pinned downloads. URL authority comes only from trusted catalog."""
import contextlib
import fcntl
import ipaddress
import os
import re
import socket
import http.client
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .common import atomic_json, read_json, sha256, checked_digest


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Download redirect rejected; catalog must use final URL')


def validate_url(url,hosts,allow_loopback=False):
    u=urllib.parse.urlsplit(url)
    if u.scheme not in ({'http','https'} if allow_loopback else {'https'}) or not u.hostname or u.username or u.password or u.hostname not in hosts or u.fragment:
        raise ValueError('URL outside configured catalog hosts')
    addresses=socket.getaddrinfo(u.hostname,u.port or (443 if u.scheme=='https' else 80),type=socket.SOCK_STREAM)
    for item in addresses:
        ip=ipaddress.ip_address(item[4][0])
        if not ip.is_global and not (allow_loopback and ip.is_loopback):raise ValueError('Private/link-local download address rejected')
    return u



def opener_for(url,hosts,allow_loopback=False):
    u=validate_url(url,hosts,allow_loopback)
    addresses=socket.getaddrinfo(u.hostname,u.port or (443 if u.scheme=='https' else 80),type=socket.SOCK_STREAM)
    ips=[item[4][0] for item in addresses]
    for address in ips:
        ip=ipaddress.ip_address(address)
        if not ip.is_global and not (allow_loopback and ip.is_loopback):raise ValueError('Unsafe resolved address')
    pinned=ips[0]
    class HTTP(http.client.HTTPConnection):
        def connect(self):self.sock=socket.create_connection((pinned,self.port),self.timeout,self.source_address)
    class HTTPS(http.client.HTTPSConnection):
        def connect(self):
            sock=socket.create_connection((pinned,self.port),self.timeout,self.source_address)
            self.sock=self._context.wrap_socket(sock,server_hostname=u.hostname)
    class HTTPHandler(urllib.request.HTTPHandler):
        def http_open(self,request):return self.do_open(HTTP,request)
    class HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self,request):return self.do_open(HTTPS,request,context=ssl.create_default_context())
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect,HTTPHandler,HTTPSHandler)

def download(url,target,expected_sha,size,hosts,progress=None,allow_loopback=False):
    validate_url(url,hosts,allow_loopback)
    checked_digest(expected_sha)
    if not isinstance(size,int) or isinstance(size,bool) or size<1 or size>100*1024**3:raise ValueError('Invalid download byte budget')
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_file() and target.stat().st_size==size and sha256(target)==expected_sha:return target
    part=target.with_suffix(target.suffix+'.part');metadata=target.with_suffix(target.suffix+'.resume.json')
    with target.with_suffix(target.suffix+'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        info=read_json(metadata) if metadata.exists() else {}
        position=part.stat().st_size if part.exists() else 0
        if info.get('url')!=url or info.get('sha256')!=expected_sha or position>size:
            position=0
        headers={'Accept-Encoding':'identity','User-Agent':'SVLINK-resource/1'}
        if position and info.get('etag','').startswith('"'):
            headers.update(Range=f'bytes={position}-',**{'If-Range':info['etag']})
        else:position=0
        opener=opener_for(url,hosts,allow_loopback)
        with opener.open(urllib.request.Request(url,headers=headers),timeout=30) as response:
            if response.headers.get('Content-Encoding','identity')!='identity':raise ValueError('Unexpected compressed HTTP response')
            if response.status==206:
                match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
                if not position or not match or int(match[1])!=position or int(match[3])!=size or response.headers.get('ETag')!=info.get('etag'):
                    metadata.unlink(missing_ok=True);part.unlink(missing_ok=True)
                    raise ValueError('Changed or invalid resumed object; session reset, retry')
            elif response.status==200:position=0
            else:raise ValueError('Unexpected download status')
            etag=response.headers.get('ETag','')
            atomic_json(metadata,dict(url=url,sha256=expected_sha,size=size,etag=etag))
            with part.open('ab' if position else 'wb') as stream:
                while True:
                    block=response.read(1024*1024)
                    if not block:break
                    position+=len(block)
                    if position>size:raise ValueError('Download exceeded signed size')
                    stream.write(block)
                    if progress:progress(position,size)
                stream.flush();os.fsync(stream.fileno())
        if position!=size or sha256(part)!=expected_sha:raise ValueError('Downloaded size/checksum mismatch; partial retained')
        os.replace(part,target);metadata.unlink(missing_ok=True)
    return target
