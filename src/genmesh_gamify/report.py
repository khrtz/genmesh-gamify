"""Verify reports: a list of pass / fail gates plus free-form info, as JSON or Markdown."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["Gate", "Report"]


@dataclass
class Gate:
    name: str
    ok: bool
    value: Any
    limit: Any
    group: str = "mesh"


@dataclass
class Report:
    asset: str
    gates: list[Gate] = field(default_factory=list)
    info: dict[str, Any] = field(default_factory=dict)

    def gate(self, name: str, ok: bool, value: Any, limit: Any, group: str = "mesh") -> bool:
        self.gates.append(Gate(name, bool(ok), value, limit, group))
        return bool(ok)

    @property
    def passed(self) -> bool:
        return all(g.ok for g in self.gates)

    @property
    def failed(self) -> list[str]:
        return [g.name for g in self.gates if not g.ok]

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset": self.asset,
            "passed": self.passed,
            "failed": self.failed,
            "gates": [asdict(g) for g in self.gates],
            "info": self.info,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Report":
        return cls(d["asset"], [Gate(**g) for g in d.get("gates", [])], dict(d.get("info", {})))

    def write_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=1, default=_jsonable), encoding="utf-8")

    @classmethod
    def read_json(cls, path: str | Path) -> "Report":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_markdown(self) -> str:
        n_ok = sum(g.ok for g in self.gates)
        lines = [
            f"# Verify: {Path(self.asset).name}",
            "",
            f"**{'PASS' if self.passed else 'FAIL'}** - {n_ok} / {len(self.gates)} gates",
            "",
            "| group | gate | result | value | limit |",
            "| --- | --- | --- | --- | --- |",
        ]
        for g in self.gates:
            lines.append(f"| {g.group} | {g.name} | {'pass' if g.ok else 'FAIL'} | {_fmt(g.value)} | {_fmt(g.limit)} |")
        if self.info:
            lines += ["", "## Info", "", "```json", json.dumps(self.info, indent=1, default=_jsonable), "```"]
        return "\n".join(lines) + "\n"

    def summary_line(self) -> str:
        return "VERIFY " + ("PASS" if self.passed else "FAIL " + ",".join(self.failed))


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v + 0.0:.4g}"
    if isinstance(v, (dict, list)):
        s = json.dumps(v, default=_jsonable)
        return s if len(s) <= 60 else s[:57] + "..."
    return str(v)


def _jsonable(o: Any) -> Any:
    try:
        import numpy as np

        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:  # pragma: no cover
        pass
    return str(o)
