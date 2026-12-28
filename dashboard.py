"""Generate an offline, self-contained report. Uses only the Python standard library."""

from pathlib import Path
import json, sys

root = Path(__file__).resolve().parent
if "--sample" in sys.argv:
    data = json.loads((root / "sample.json").read_text())
else:
    data = {p.stem: json.loads(p.read_text()) for p in (root / ".run").glob("*.json")}
if not data:
    sys.exit("Run a scenario or use --sample.")
target = root / "tracelens.html"
target.write_text(
    (root / "code" / "viewer.html.in")
    .read_text()
    .replace("__RESULTS__", json.dumps(data).replace("<", r"\u003c"))
)
print(target)
