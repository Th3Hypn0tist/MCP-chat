"""Normalize user-entered Ollama server addresses."""
from urllib.parse import urlsplit, urlunsplit


def normalize_endpoint(value):
    value = value.strip()
    if not value:
        raise ValueError("Enter the Ollama IP address or URL.")
    explicit_scheme = "://" in value
    if not explicit_scheme:
        value = "http://" + value
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Use an IP address, hostname or HTTP(S) URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Credentials in the URL are not supported.")
    if parsed.query or parsed.fragment:
        raise ValueError("The endpoint must not contain a query or fragment.")
    if any(c.isspace() for c in parsed.netloc):
        raise ValueError("The server address must not contain spaces.")
    port = parsed.port
    if port == 0:
        raise ValueError("Invalid port.")
    netloc = parsed.netloc
    if not explicit_scheme and port is None:
        netloc += ":11434"
    return urlunsplit((parsed.scheme, netloc, parsed.path.rstrip("/"), "", ""))
