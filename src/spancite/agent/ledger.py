from dataclasses import dataclass, field

from spancite.tools.models import Evidence, Result


@dataclass(slots=True)
class EvidenceLedger:
    items: dict[str, Evidence] = field(default_factory=dict)

    def add(self, result: Result) -> None:
        for item in result.items:
            self.items[item.ref] = item.model_copy(deep=True)
