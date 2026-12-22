from pathlib import Path

import yaml

from ..config import ROOT
from ..schemas import SkillMetadata


class SkillLoader:
    def __init__(self, skills_dir: Path = ROOT / "skills"):
        self.skills_dir = Path(skills_dir)

    def _scan(self):
        for path in sorted(self.skills_dir.glob("*/SKILL.md")):
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            if not lines or lines[0] != "---" or "---" not in lines[1:]:
                raise ValueError(f"Missing YAML frontmatter: {path}")
            end = lines.index("---", 1)
            fields = yaml.safe_load("\n".join(lines[1:end]))
            metadata = SkillMetadata(**fields, path=str(path))
            yield metadata, "\n".join(lines[end + 1:]).strip()

    def list_skills(self):
        return [meta for meta, _ in self._scan()]

    def load_skills(self, skill_ids):
        enabled = set(skill_ids)
        return [(meta, body) for meta, body in self._scan() if meta.id in enabled]

    def build_role_skill_prompt(self, role, enabled_skill_ids):
        bodies, events = [], []
        for meta, body in self.load_skills(enabled_skill_ids):
            if role in meta.target_roles:
                bodies.append(body)
                events.append(dict(skill_id=meta.id, name=meta.name, path=meta.path,
                                   target_roles=meta.target_roles, content_preview=body[:160]))
        return "\n\n".join(bodies), events
