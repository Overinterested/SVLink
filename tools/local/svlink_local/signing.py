"""Ed25519 using the installed OpenSSL 3 runtime; keys are explicit trust anchors."""
import base64
import subprocess
import tempfile
from pathlib import Path
from .common import canonical, digest_value


def keygen(private,public):
    private,public=Path(private),Path(public)
    if private.exists() or public.exists():raise ValueError('Refuse to overwrite signing keys')
    private.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',str(private)],check=True,timeout=30)
    private.chmod(0o600)
    subprocess.run(['openssl','pkey','-in',str(private),'-pubout','-out',str(public)],check=True,timeout=30)


def sign(payload,private,key_id):
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);(root/'payload').write_bytes(canonical(payload))
        subprocess.run(['openssl','pkeyutl','-sign','-rawin','-inkey',str(private),'-in',str(root/'payload'),'-out',str(root/'signature')],check=True,timeout=30)
        signature=base64.b64encode((root/'signature').read_bytes()).decode()
    return dict(payload=payload,signature=dict(algorithm='Ed25519',keyId=key_id,value=signature,payloadDigest=digest_value(payload)))


def verify(envelope,public,key_id=None):
    payload=envelope['payload'];signature=envelope['signature']
    if signature['algorithm']!='Ed25519' or signature['payloadDigest']!=digest_value(payload) or key_id is not None and signature['keyId']!=key_id:
        raise ValueError('Signature identity mismatch')
    raw=base64.b64decode(signature['value'],validate=True)
    if len(raw)!=64:raise ValueError('Invalid signature size')
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);(root/'payload').write_bytes(canonical(payload));(root/'signature').write_bytes(raw)
        result=subprocess.run(['openssl','pkeyutl','-verify','-rawin','-pubin','-inkey',str(public),'-in',str(root/'payload'),'-sigfile',str(root/'signature')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        if result.returncode:raise ValueError('Untrusted or modified signed payload')
    return payload
