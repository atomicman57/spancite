import hashlib
import json
import re
from pathlib import Path
from typing import Any

from spancite.providers.base import CompletionRequest, CompletionResponse


def request_key(request: CompletionRequest) -> str:
    data = request.model_dump(mode="json")
    for message in data["messages"]:
        # Replace only generated outer envelope attributes. Telemetry is HTML-escaped.
        message["content"] = re.sub(
            r'(<\/?untrusted_data boundary=")[a-f0-9]{32}("[^>]*>)',
            r"\1RUN_BOUNDARY\2",
            message["content"],
        )
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ReplayMiss(ValueError):
    pass


class ReplayProvider:
    name = "replay"

    def __init__(self, directory: Path):
        self.directory = directory

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        path = self.directory / (request_key(request) + ".json")
        if not path.exists():
            raise ReplayMiss("re-record needed: strict replay cassette miss")
        data: Any = json.loads(path.read_text())
        return CompletionResponse.model_validate(data["response"])


def record(
    directory: Path,
    request: CompletionRequest,
    response: CompletionResponse,
    *,
    source: str = "synthetic-scripted",
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (request_key(request) + ".json")
    data = {
        "source": source,
        "request_hash": request_key(request),
        "response": response.model_dump(mode="json"),
    }
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
