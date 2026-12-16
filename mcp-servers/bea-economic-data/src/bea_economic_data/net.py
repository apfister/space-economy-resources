"""HTTPS for the vendored BEA client: IPv4 first and bounded timeouts.

Some networks advertise IPv6 but drop its traffic; trying those addresses first stalls each request until the
connect times out. The original client also opened URLs without a timeout, so a stalled response never returned."""

import http.client
import socket
from urllib.request import HTTPSHandler, Request, build_opener

USER_AGENT = "bea-economic-data-mcp/0.1.0"
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 60.0


def _connect(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    host, port = address
    read_timeout = socket.getdefaulttimeout() if timeout is socket._GLOBAL_DEFAULT_TIMEOUT else timeout
    connect_timeout = CONNECT_TIMEOUT if read_timeout is None else min(CONNECT_TIMEOUT, read_timeout)
    addresses = sorted(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM),
                       key=lambda info: info[0] != socket.AF_INET)
    error: OSError | None = None
    for family, kind, proto, _, sockaddr in addresses:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(connect_timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
        except OSError as exc:
            sock.close()
            error = exc
            continue
        sock.settimeout(read_timeout)
        return sock
    raise error or OSError(f"No addresses found for {host}.")


class _Connection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect


class _HTTPS(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Connection, req, context=self._context)


def urlopen(url: str):
    """Drop-in for urllib.request.urlopen(url) as the BEA client uses it."""
    return build_opener(_HTTPS()).open(Request(url, headers={"User-Agent": USER_AGENT}), timeout=READ_TIMEOUT)
