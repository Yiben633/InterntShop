"""Small request-boundary checks shared by state-changing API routes."""

import re
from ipaddress import IPv6Address

from fastapi import HTTPException, Request

# Serialized browser origins use ASCII hosts (including IDNA A-labels).
# URL parsers can silently discard tabs and empty query/fragment delimiters.
_WEB_ORIGIN = re.compile(
    r"(https?)://([a-z0-9._-]+|\[[0-9a-f:.]+\])(?::([0-9]{1,5}))?", re.ASCII | re.IGNORECASE
)


def _origin_tuple(value: str) -> tuple[str, str, int] | None:
    """Parse a serialized web origin without accepting paths or userinfo."""
    if len(value) > 2048 or (match := _WEB_ORIGIN.fullmatch(value)) is None:
        return None
    scheme, host, raw_port = match.groups()
    scheme = scheme.lower()
    port = int(raw_port) if raw_port else (443 if scheme == "https" else 80)
    if not 1 <= port <= 65535:
        return None
    if host.startswith("["):
        try:
            host = str(IPv6Address(host[1:-1]))
        except ValueError:
            return None
    elif any(not 1 <= len(label) <= 63 for label in host.removesuffix(".").split(".")):
        return None
    return scheme, host.lower(), port


def require_same_origin(request: Request) -> None:
    """Reject write requests without exactly one same-origin browser proof."""
    origins = request.headers.getlist("origin")
    hosts = request.headers.getlist("host")
    if len(origins) != 1 or len(hosts) != 1:
        raise HTTPException(status_code=403, detail="CSRF_VALIDATION_FAILED")
    supplied = _origin_tuple(origins[0])
    expected = _origin_tuple(f"{request.scope['scheme']}://{hosts[0]}")
    if supplied is None or supplied != expected:
        raise HTTPException(status_code=403, detail="CSRF_VALIDATION_FAILED")
