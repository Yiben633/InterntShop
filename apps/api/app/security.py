"""Small request-boundary checks shared by state-changing API routes."""

from urllib.parse import urlsplit

from fastapi import HTTPException, Request


def _origin_tuple(value: str) -> tuple[str, str, int] | None:
    """Parse a serialized web origin without accepting paths or userinfo."""
    if not value or len(value) > 2048:
        return None
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if (
        scheme not in {"http", "https"}
        or host is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return None
    try:
        normalized_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    normalized_port = port if port is not None else (443 if scheme == "https" else 80)
    return scheme, normalized_host, normalized_port


def require_same_origin(request: Request) -> None:
    """Reject write requests without exactly one same-origin browser proof."""
    origins = request.headers.getlist("origin")
    if len(origins) != 1:
        raise HTTPException(status_code=403, detail="CSRF_VALIDATION_FAILED")
    supplied = _origin_tuple(origins[0])
    expected = _origin_tuple(f"{request.url.scheme}://{request.url.netloc}")
    if supplied is None or supplied != expected:
        raise HTTPException(status_code=403, detail="CSRF_VALIDATION_FAILED")
