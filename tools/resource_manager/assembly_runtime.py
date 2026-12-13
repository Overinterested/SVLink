"""Keep annotation resource conversion off login nodes."""
import os
import socket


def require_compute_host(hostname=None, allowed_hosts=None):
    host = (hostname or socket.gethostname()).split('.')[0].lower()
    configured = os.environ.get('ASSEMBLY_COMPUTE_HOSTS', '') if allowed_hosts is None else allowed_hosts
    allowed = {h.strip().lower() for h in configured.split(',') if h.strip()}
    if host in ('web01', 'pogweb01') or host.startswith('login'):
        raise RuntimeError('Conversion refused on login node '+host+'; run on compute01. Download/plan actions are allowed here.')
    if allowed and host not in allowed:
        raise RuntimeError('Conversion host '+host+' is not in ASSEMBLY_COMPUTE_HOSTS='+configured)
    return host


if __name__ == '__main__':
    print('[COMPUTE_NODE] '+require_compute_host())
