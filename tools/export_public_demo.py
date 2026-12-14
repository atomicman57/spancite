import asyncio
import tempfile
from pathlib import Path

from spancite.public_demo import build_demo, dump_demo, render_demo_page


def main() -> None:
    destination = Path(__file__).resolve().parents[1] / "web"
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        view = asyncio.run(build_demo(Path(tmp) / "demo.db"))
    if view.report.status != "complete":
        raise SystemExit(f"demo replay status is {view.report.status}")
    (destination / "demo.json").write_text(dump_demo(view))
    (destination / "index.html").write_text(render_demo_page(view))


if __name__ == "__main__":
    main()
