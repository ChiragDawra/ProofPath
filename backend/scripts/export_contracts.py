"""Write contracts/openapi.json from the API. Run after changing contracts.py or a route."""

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).parent.parent
TARGET = BACKEND.parent / "contracts" / "openapi.json"


def render() -> str:
    from proofpath.main import app

    return json.dumps(app.openapi(), indent=2) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))
    TARGET.write_text(render())
    print(f"Wrote {TARGET}")
