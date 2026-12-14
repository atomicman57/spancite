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


def prompt_hash() -> str:
    return hashlib.sha256(
        (PROMPT + json.dumps([*specs(), SUBMIT], sort_keys=True)).encode()
    ).hexdigest()
