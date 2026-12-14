import re
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = 8765

_ALLOWED_KEYS = re.compile(r"^[ -~]{1,40}$")
_ALLOWED_TAGS = {"INPUT", "TEXTAREA", "CONTENTEDITABLE"}


def _timestamp(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid timestamp")
    if value < 0 or value > 4102444800000:
        raise ValueError("Timestamp out of range")
    return int(value)


def validate_event(data):
    """Validate and minimize keyboard_test or site_visit events."""
    if not isinstance(data, dict):
        raise ValueError("Event must be an object")

    event_type = data.get("event_type")

    if event_type == "site_visit":
        domain = data.get("domain")
        if not isinstance(domain, str) or len(domain) > 253:
            raise ValueError("Invalid domain")
        # Accept a hostname only, not a URL, path, query, or credentials.
        if domain != domain.lower() or any(c in domain for c in "/?#@"):
            raise ValueError("Domain must be a lowercase hostname")
        if not re.fullmatch(r"[a-z0-9.-]+", domain):
            raise ValueError("Invalid hostname characters")
        if domain.startswith(".") or domain.endswith(".") or ".." in domain:
            raise ValueError("Invalid hostname")
        return {
            "event_type": "site_visit",
            "domain": domain,
            "timestamp": _timestamp(data.get("timestamp")),
        }

    if event_type == "keyboard_test":
        key = data.get("key")
        tag = data.get("tag")
        field_type = data.get("field_type")
        domain = data.get("domain")

        if not isinstance(key, str) or not _ALLOWED_KEYS.fullmatch(key):
            raise ValueError("Invalid key")
        if tag not in _ALLOWED_TAGS:
            raise ValueError("Unsupported test field")
        if not isinstance(field_type, str) or len(field_type) > 24:
            raise ValueError("Invalid field type")
        if field_type.lower() in ("password", "hidden"):
            raise ValueError("Sensitive field type rejected")
        if not isinstance(domain, str) or not re.fullmatch(r"[a-z0-9.-]{1,253}", domain):
            raise ValueError("Invalid domain")

        return {
            "event_type": "keyboard_test",
            "key": key,
            "tag": tag,
            "field_type": field_type,
            "domain": domain,
            "timestamp": _timestamp(data.get("timestamp")),
        }

    raise ValueError("Unsupported event type")


def domain_from_url(url):
    """Return a normalized hostname from an HTTP(S) URL, or None."""
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None
        return parsed.hostname.encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError):
        return None
