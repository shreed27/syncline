"""Requests to addresses users type in. The host is resolved once, every address is checked, and the connection goes to
the address that was checked: a name that changes between the check and the request can't lead into a private network.
Applies to every redirect too."""
import ipaddress
import socket

import httpx


class UnsafeAddress(httpx.TransportError):
    pass


def public_ips(host: str, port: int = 443) -> list[str]:
    """The host's addresses. Raises UnsafeAddress when any isn't on the public internet, socket.gaierror when there are none."""
    ips = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)))
    for s in ips:
        ip = ipaddress.ip_address(s.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise UnsafeAddress(f"{host} points to a private address")
    return ips


class PinnedTransport(httpx.HTTPTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.scheme != "https":
            raise UnsafeAddress("Only https addresses are allowed")
        try:
            ips = public_ips(host, request.url.port or 443)
        except socket.gaierror as e:
            raise httpx.ConnectError(f"Couldn't find {host}") from e
        # IPv4 first: many servers have no IPv6 route. The Host header is already set; TLS still checks the real name.
        ip = next((i for i in ips if ":" not in i), ips[0])
        pinned = httpx.Request(request.method, request.url.copy_with(host=ip), headers=request.headers, stream=request.stream,
                               extensions={**request.extensions, "sni_hostname": host})
        response = super().handle_request(pinned)
        response.request = request
        return response


_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(transport=PinnedTransport(), follow_redirects=False, trust_env=False)
    return _client
