"""boot.py — starts one app of the office with the Python engine (platform/golib/run, DGO-4049).

    python boot.py <entry>      DGO_SOCKET, DGO_PORT

The app is run exactly as its container runs it, and listens on its own port (DGO_PORT). Here that one listener is a
Unix socket in the core's private directory, because every app on a phone may connect to a loopback port. Any other
port the app opens is left alone.
"""
import os
import runpy
import socket
import socketserver
import sys

SOCK, PORT = os.environ["DGO_SOCKET"], int(os.environ["DGO_PORT"])
#: What a handler is told of its caller: the core, on this machine. A Unix socket has no address, and the standard
#: handler reads the first item of one.
CALLER = ("127.0.0.1", 0)


def listener():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(SOCK)
    os.chmod(SOCK, 0o600)
    return s


def standard_library():
    """http.server and everything built on socketserver.TCPServer."""
    init, bind, get = socketserver.TCPServer.__init__, socketserver.TCPServer.server_bind, socketserver.TCPServer.get_request

    def __init__(self, server_address, *a, **k):
        self._office = server_address[1] == PORT
        init(self, server_address, *a, **k)

    def server_bind(self):
        if not self._office:
            return bind(self)
        self.socket.close()
        self.socket = listener()
        self.request_queue_size = 128          # it is 5, and a Unix socket refuses the sixth at once where TCP waits

    def get_request(self):
        conn, addr = get(self)
        return conn, (CALLER if self._office else addr)

    socketserver.TCPServer.__init__ = __init__
    socketserver.TCPServer.server_bind = server_bind
    socketserver.TCPServer.get_request = get_request
    import http.server
    named = http.server.HTTPServer.server_bind

    def http_bind(self):                       # it asks the DNS for the address's name, which a socket has none of
        if not self._office:
            return named(self)
        server_bind(self)
        self.server_name, self.server_port = "localhost", PORT

    http.server.HTTPServer.server_bind = http_bind


def uvicorn():
    """FastAPI and Starlette apps, by `uvicorn.run(app, port=…)` in the entry — where uvicorn is installed."""
    try:
        import uvicorn.config as c
    except ImportError:
        return
    init = c.Config.__init__

    def __init__(self, *a, **k):
        init(self, *a, **k)
        if self.port == PORT and self.uds is None and self.fd is None:
            self.uds = SOCK

    c.Config.__init__ = __init__


if __name__ == "__main__":
    entry = os.path.abspath(sys.argv[1])
    standard_library()
    uvicorn()
    sys.argv = [entry]
    sys.path[0] = os.path.dirname(entry)
    runpy.run_path(entry, run_name="__main__")
