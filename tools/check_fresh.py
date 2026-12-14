from datetime import date
from pathlib import Path

from spancite.evals.freshness import check_fresh

print(check_fresh(Path("evals/reports"), Path("evals/freshness-exception.json"), date.today()))
