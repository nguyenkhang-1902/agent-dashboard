import json
import os
from pathlib import Path


class StateStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def save(self, records: list[dict]) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(records, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def remove(self, agent_id: str) -> None:
        self.save([r for r in self.load() if r["agent_id"] != agent_id])

    def upsert(self, record: dict) -> None:
        records = [r for r in self.load() if r["agent_id"] != record["agent_id"]]
        records.append(record)
        self.save(records)
