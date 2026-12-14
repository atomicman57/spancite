import html
import re
import secrets
import unicodedata


def sanitize(text: str, limit: int = 2000) -> str:
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    return "".join(c for c in text if not unicodedata.category(c).startswith("C"))[:limit]


def envelope(text: str, boundary: str, source: str = "telemetry") -> str:
    # Encode angle brackets so even a known boundary cannot create markup.
    content = html.escape(sanitize(text, 8192), quote=False)
    return (
        f'<untrusted_data boundary="{boundary}" source="{source}">'
        f'{content}</untrusted_data boundary="{boundary}">'
    )


def new_boundary() -> str:
    return secrets.token_hex(16)


def inert(text: str) -> str:
    text = sanitize(text, 16000)
    text = re.sub(r"(?i)(?:https?://|www\.)[^\s<>]*", "[URL removed]", text)
    return html.escape(text).translate({ord(c): "\\" + c for c in "\\`*_{}[]()#!|>~"})
