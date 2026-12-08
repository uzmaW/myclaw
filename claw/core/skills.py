"""Skills: repeatable workflows encoded as markdown and injected into the system prompt."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

# claw/core/skills.py → the markdown skills live in claw/skills/, one level up from this package
SKILL_DIR = Path(__file__).resolve().parent.parent / "skills"
_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass
class Skill:
    name: str
    description: str
    body: str
    triggers: list[str] = field(default_factory=list)
    always: bool = False
    source: str = ""
    category: str = "Workflows"

    @property
    def preview(self) -> str:
        return self.body.strip().splitlines()[0] if self.body.strip() else ""


def _parse(path: Path) -> Skill | None:
    text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(text)
    meta: dict = {}
    body = text
    if match:
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        body = text[match.end():]
    name = str(meta.get("name") or path.stem)
    triggers = meta.get("triggers") or []
    if isinstance(triggers, str):
        triggers = [t.strip() for t in triggers.split(",")]
    # Infer category from filename: "csv-analysis" -> "Analysis", "pdf-workflow" -> "Documents", etc.
    category_map = {
        "csv": "Analysis",
        "pdf": "Documents",
        "rag": "Search",
        "report": "Reports",
        "forecast": "Forecasting",
        "tool": "Core",
    }
    category = meta.get("category", "Workflows")
    if not category:
        for key, cat in category_map.items():
            if key in path.stem.lower():
                category = cat
                break
        else:
            category = "Workflows"
    return Skill(
        name=name,
        description=str(meta.get("description") or "").strip(),
        body=body.strip(),
        triggers=[str(t).lower() for t in triggers],
        always=bool(meta.get("always", False)),
        source=path.name,
        category=str(category),
    )


@lru_cache(maxsize=1)
def load_skills() -> tuple[Skill, ...]:
    if not SKILL_DIR.exists():
        return ()
    skills = []
    for path in sorted(SKILL_DIR.glob("*.md")):
        try:
            skill = _parse(path)
        except Exception:  # noqa: BLE001
            continue
        if skill:
            skills.append(skill)
    return tuple(skills)


def _trigger_hits(triggers: list[str], text: str) -> int:
    """Whole-word matches only, so 'total' does not fire on 'totally'."""
    return sum(1 for t in triggers if t and re.search(rf"\b{re.escape(t)}\b", text))


def select_skills(user_text: str, limit: int = 3) -> list[Skill]:
    text = (user_text or "").lower()
    scored: list[tuple[int, Skill]] = []
    for skill in load_skills():
        if skill.always:
            scored.append((10_000, skill))
            continue
        score = _trigger_hits(skill.triggers, text)
        if score:
            scored.append((score, skill))
    scored.sort(key=lambda pair: -pair[0])
    return [s for _, s in scored[:limit]]


def render_skills(skills: list[Skill]) -> str:
    if not skills:
        return ""
    blocks = []
    for skill in skills:
        header = f"## Skill: {skill.name}"
        if skill.description:
            header += f" — {skill.description}"
        blocks.append(f"{header}\n{skill.body}")
    return "\n\n".join(blocks)


def skill_catalog() -> str:
    lines = []
    for skill in load_skills():
        flags = " [always]" if skill.always else ""
        lines.append(f"- {skill.name}{flags}: {skill.description}")
    return "\n".join(lines) or "(no skills installed)"
