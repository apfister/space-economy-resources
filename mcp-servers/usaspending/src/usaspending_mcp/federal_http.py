"""Read JSON from the public USAspending.gov API with the standard library.

Connections try IPv4 addresses first, each with a short connect timeout. Some networks advertise IPv6 but drop
its traffic; trying those addresses first stalls every request until the connect times out.

The read timeout leaves room for slow USAspending responses: plain award lookups have taken 15 seconds."""

from datetime import date, timedelta
import http.client
import json
import socket
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

USER_AGENT = "space-economy-usaspending-mcp/0.1.0"
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 40.0


class FederalAPIError(RuntimeError):
    def __init__(self, service: str, status: int):
        self.status = status
        super().__init__(f"{service} returned HTTP {status}.")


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


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Answers must come from the API host that was asked.
        return None


def request_json(service: str, url: str, *, payload: dict | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    request = Request(url, data=body, headers=headers)
    try:
        with build_opener(_HTTPS(), _NoRedirects()).open(request, timeout=READ_TIMEOUT) as response:
            return json.load(response)
    except HTTPError as error:
        raise FederalAPIError(service, error.code) from None
    except (URLError, OSError):
        raise RuntimeError(f"The {service} request could not connect or timed out.") from None
    except (ValueError, UnicodeError):
        raise RuntimeError(f"{service} returned an invalid JSON response.") from None


def _day(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"Use YYYY-MM-DD for {name}.") from None


def date_range(start: str | None, end: str | None, default_days: int) -> tuple[date, date]:
    last = _day(end, "end_date") if end else date.today()
    first = _day(start, "start_date") if start else last - timedelta(days=default_days - 1)
    if first > last:
        raise ValueError("The start date must be on or before the end date.")
    return first, last
