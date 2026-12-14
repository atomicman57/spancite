from collections.abc import Iterable

from spancite.providers.base import CompletionRequest, CompletionResponse


class ScriptedProvider:
    name = "scripted"

    def __init__(self, replies: Iterable[CompletionResponse]):
        self.replies = iter(replies)
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request.model_copy(deep=True))
        return next(self.replies, CompletionResponse(stop_reason="error"))
