from typing import Any

from spancite.providers.base import CompletionRequest


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    # Resolve refs to keep the terminal tool portable across strict-tool implementations.
    definitions = schema.get("$defs", {})

    def visit(value: Any) -> Any:
        if isinstance(value, list):
            return [visit(x) for x in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            return visit(definitions[value["$ref"].split("/")[-1]])
        out = {
            k: visit(v)
            for k, v in value.items()
            if k
            not in (
                "$defs",
                "title",
                "default",
                "minimum",
                "maximum",
                "minLength",
                "maxLength",
                "minItems",
                "maxItems",
                "pattern",
            )
        }
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        return out

    result: dict[str, Any] = visit(schema)
    return result


def tool_schemas(request: CompletionRequest) -> list[dict[str, Any]]:
    return [
        {
            "name": x["name"],
            "description": x["description"],
            "schema": strict_schema(x["input_schema"]),
        }
        for x in request.tools
    ]
