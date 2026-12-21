"""Build roster payloads from the fixture with fresh timestamps."""

import json
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "roster.json"


def roster_payload(now: float, **overrides) -> bytes:
    """Fixture roster with every `age` set to `now`; overrides map call -> dict (merged) or None (removed)."""
    data = json.loads(FIXTURE.read_text())
    for call, change in overrides.items():
        if change is None:
            data.pop(call, None)
        else:
            data[call] = {**data.get(call, data["WB4EWS"]), **change}
    for entry in data.values():
        entry["age"] = int(now)
    return json.dumps(data).encode()
