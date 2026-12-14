import json
from typing import Any


class InvalidStoredData(ValueError):
    pass


def load_attributes(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (ValueError, TypeError) as error:
        raise InvalidStoredData("invalid stored attributes") from error
    if not isinstance(value, dict):
        raise InvalidStoredData("stored attributes must be an object")
    return value
