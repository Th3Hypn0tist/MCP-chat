"""Preserve Ollama's diagnostic response rather than just the HTTP status."""
import json


def describe_http_error(exc):
    try:
        body = exc.read(65536).decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
            detail = data.get("error", body) if isinstance(data, dict) else body
        except ValueError:
            detail = body
        return f"HTTP {exc.code}: {detail or exc.reason}"
    except Exception:
        return str(exc)
    finally:
        exc.close()
