"""Reviewed demo sections. Effective dates use the simulation's local calendar."""
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[3] / "policies/demo/procedures.json"


@dataclass(frozen=True)
class Section:
    corpus: str
    policy_id: str
    version: str
    section: str
    heading: str
    text: str
    owner: str
    priority: int
    start: date
    end: date | None
    action: str
    after_hours: int | None = None
    within_hours: int | None = None

    @property
    def digest(self):
        data = json.dumps(asdict(self), sort_keys=True, default=str, separators=(",", ":"))
        return sha256(data.encode()).hexdigest()

    @property
    def evidence_id(self):
        return f"{self.corpus}.{self.policy_id}.v{self.version}.{self.section}.{self.digest}"

    def active(self, day):
        return self.start <= day and (self.end is None or day < self.end)


def load_sections() -> tuple[Section, ...]:
    sections = []
    actions = {"dispatch": "seller_follow_up", "carrier": "carrier_follow_up",
               "ambiguous": "manual_review"}
    for row in json.loads(SOURCE.read_text(encoding="utf-8")):
        row["start"] = date.fromisoformat(row["start"])
        if row["end"] is not None:
            row["end"] = date.fromisoformat(row["end"])
        item = Section(**row)
        if (item.corpus != "demo" or item.action != actions[item.policy_id]
                or not item.active(item.start) or type(item.priority) is not int
                or not all(isinstance(s, str) and s.strip() for s in
                           (item.version, item.section, item.heading, item.text, item.owner))):
            raise ValueError("Invalid demo section")
        for value, required in ((item.after_hours, item.policy_id == "dispatch"),
                                (item.within_hours, item.policy_id != "ambiguous")):
            if required and (type(value) is not int or value <= 0) or not required and value is not None:
                raise ValueError("Invalid rule threshold")
        sections.append(item)
    if len({(s.policy_id, s.version, s.section) for s in sections}) != len(sections):
        raise ValueError("Duplicate section")
    return tuple(sections)
