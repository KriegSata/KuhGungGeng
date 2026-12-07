"""Local trial server with outbound Python sockets denied before model imports."""
import ipaddress
import os
import sys


def allow_loopback(event, args):
    if event == 'socket.connect':
        address = args[1]
        if isinstance(address, tuple):
            host = address[0]
            try:
                local = ipaddress.ip_address(host).is_loopback
            except ValueError:
                local = host == 'localhost'
            if not local:
                raise OSError('Offline trial blocks external connections')
    elif event == 'socket.getaddrinfo' and args[0] not in (None, 'localhost', '127.0.0.1', '::1'):
        try:
            local = ipaddress.ip_address(args[0]).is_loopback
        except ValueError:
            local = False
        if not local:
            raise OSError('Offline trial blocks external DNS')


if __name__ == '__main__':
    sys.addaudithook(allow_loopback)
    # Direct script execution must still find the repository's backend package.
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ultralytics import settings
    settings.update({'sync': False})
    import uvicorn
    uvicorn.run('backend.main:app', host='127.0.0.1', port=int(os.environ['SHELLFIE_TRIAL_API_PORT']))
