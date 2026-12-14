from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting
from ..schemas import SkillOut


def _source_dirs() -> list[Path]:
    candidates = []
    env_source = os.getenv("NEXUS_SKILLS_SOURCE")
    if env_source:
        candidates.append(Path(env_source))
    candidates.append(Path(__file__).resolve().parents[4] / "skills")
    candidates.append(settings.skills_dir)
    return [path for path in candidates if path.is_dir()]


def _parse_skill(path: Path, source: str) -> SkillOut | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    metadata: dict[str, Any] = {}
    body = text
    if text.startswith("---"):
        _, front, body = text.split("---", 2)
        try:
            metadata = yaml.safe_load(front) or {}
        except yaml.YAMLError:
            metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    name = metadata.get("name") or path.parent.name.replace("-", " ").title()
    return SkillOut(
        id=f"{source}:{path.parent.name}",
        name=str(name),
        description=str(metadata.get("description") or body.strip().splitlines()[0][:300]),
        category=str(metadata.get("category") or "software-development"),
        source=source,
        path=str(path),
        version=str(metadata.get("version") or "0.1.0"),
        permissions=[str(item) for item in metadata.get("permissions") or []],
    )


def scan_skills(project_id: str | None = None, db: Session | None = None) -> list[SkillOut]:
    skills: dict[str, SkillOut] = {}
    for directory in _source_dirs():
        for path in sorted(directory.glob("*/SKILL.md")):
            source = "global" if directory == settings.skills_dir else "builtin"
            skill = _parse_skill(path, source)
            if skill:
                skills[skill.id] = skill
    if db and project_id:
        from ..models import Project

        project = db.get(Project, project_id)
        if project:
            project_skills = Path(project.path) / ".nexus" / "skills"
            for path in sorted(project_skills.glob("*/SKILL.md")):
                skill = _parse_skill(path, "project")
                if skill:
                    skills[skill.id] = skill
    stored = db.get(AppSetting, "skills_enabled") if db else None
    enabled = stored.value if stored else {}
    result = []
    for skill in skills.values():
        skill.enabled = bool(enabled.get(skill.id, True))
        result.append(skill)
    return sorted(result, key=lambda item: (item.category, item.name))


def set_skill_enabled(db: Session, skill_id: str, enabled: bool) -> None:
    stored = db.get(AppSetting, "skills_enabled")
    value = dict(stored.value) if stored else {}
    value[skill_id] = enabled
    if stored:
        stored.value = value
    else:
        db.add(AppSetting(key="skills_enabled", value=value))
    db.commit()


def import_skill(db: Session, source_path: str) -> SkillOut:
    source = Path(source_path).expanduser().resolve()
    skill_file = source / "SKILL.md" if source.is_dir() else source
    if not skill_file.is_file():
        raise ValueError("A SKILL.md file is required")
    destination = settings.skills_dir / skill_file.parent.name
    if destination.exists():
        raise ValueError("A skill with this directory name is already installed")
    shutil.copytree(
        skill_file.parent, destination, ignore=shutil.ignore_patterns(".git", "__pycache__")
    )
    skill = _parse_skill(destination / "SKILL.md", "global")
    if not skill:
        raise ValueError("Skill metadata could not be read")
    return skill
