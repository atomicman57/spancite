import hashlib
import json
from importlib.resources import files

from spancite.agent.report import Report
from spancite.tools.registry import specs

PROMPT = files("spancite.agent").joinpath("prompts/v1/system.md").read_text()
SUBMIT = {
    "name": "submit_report",
    "description": "Finish with an evidence-grounded report.",
    "input_schema": Report.model_json_schema(),
}


def prompt_hash(model: str = "") -> str:
    # Hash behavior as well as schema: adapter rewrites and verifier changes invalidate evidence.
    sources = [
        files("spancite").joinpath(path).read_text()
        for path in (
            "providers/anthropic.py",
            "providers/openai.py",
            "providers/wire.py",
            "agent/briefing.py",
            "agent/loop.py",
            "agent/verify.py",
            "agent/guard.py",
            "tools/registry.py",
            "store/ingest.py",
            "otlp/decode.py",
            "otlp/models.py",
        )
    ]
    return hashlib.sha256(
        json.dumps([model, PROMPT, [*specs(), SUBMIT], sources], sort_keys=True).encode()
    ).hexdigest()
