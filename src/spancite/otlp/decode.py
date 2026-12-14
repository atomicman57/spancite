import gzip
import io
import json
from typing import Any


class PayloadTooLarge(ValueError):
    pass


def decode(body: bytes, *, compressed: bool = False, cap: int = 4 * 1024 * 1024) -> dict[str, Any]:
    if len(body) > cap:
        raise PayloadTooLarge("compressed/request body exceeds cap")
    if compressed:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                body = stream.read(cap + 1)
        except (OSError, EOFError) as error:
            raise ValueError("invalid gzip") from error
    if len(body) > cap:
        raise PayloadTooLarge("expanded body exceeds cap")
    payload: Any = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("OTLP envelope must be an object")
    return payload
