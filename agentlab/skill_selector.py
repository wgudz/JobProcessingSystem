"""Discover verified Skills and select an analysis procedure."""

import re

from dataclasses import dataclass
from pathlib import Path

from .skill_loader import (
    load_skill,
    SKILL_NAME_RE
)


DEFAULT_SKILL = 'job-processing-triage'


SKILL_RULES = {
    'job-processing-triage': (
        r'\b(?:queues?|priorit(?:y|ies)|workers?|'
        r'kolejk\w*|priorytet\w*)\b'
    ),

    'job-regression-triage': (
        r'\b(?:regressions?|regresj\w*|'
        r'previously (?:passed|worked)|'
        r'wcześniej działa\w*)\b'
    ),

    'job-concurrency-review': (
        r'\b(?:race conditions?|data races?|deadlocks?|'
        r'mutex(?:es)?|synchroni[sz]\w*|'
        r'współbież\w*|zakleszcz\w*|wyścig\w*)\b'
    ),

    'job-pr-review': (
        r'\b(?:pr|pull requests?|pre[- ]merge|'
        r'merge review)\b'
    )
}


@dataclass(frozen=True)
class SkillInfo:

    name: str
    description: str
    path: str


@dataclass
class SkillCatalog:

    skills: dict[str, SkillInfo]
    rejected: dict[str, str]


def parse_skill_info(name: str, content: str) -> SkillInfo:

    frontmatter = content[4:].split(
        '\n---\n',
        1
    )[0]

    fields = {}

    for line in frontmatter.splitlines():

        match = re.fullmatch(
            r'(name|description):[ \t]*(.*)',
            line
        )

        if not match:
            continue

        key, value = match.groups()

        if key in fields:
            raise ValueError(
                f'Duplicate Skill field: {key}'
            )

        fields[key] = value.strip()

    if fields.get('name') != name:
        raise ValueError(
            'Skill name does not match directory name'
        )

    description = fields.get(
        'description',
        ''
    )

    if (
        not description
        or description.lower() in (
            'null', '~', '""', "''"
        )
        or description.startswith(('#', '|', '>'))
    ):
        raise ValueError(
            'Skill description is missing or invalid'
        )

    return SkillInfo(
        name=name,
        description=description,
        path=f'skills/{name}/SKILL.md'
    )


def discover_skills(skills_root: Path) -> SkillCatalog:

    root = Path(skills_root).resolve(strict=True)

    skills = {}
    rejected = {}

    for entry in sorted(
        root.iterdir(),
        key=lambda item: item.name
    ):

        if not SKILL_NAME_RE.fullmatch(entry.name):
            continue

        if (
            not entry.is_dir()
            and not entry.is_symlink()
        ):
            continue

        try:
            content = load_skill(
                root,
                entry.name
            )

            info = parse_skill_info(
                entry.name,
                content
            )

        except (OSError, ValueError, RuntimeError) as exc:

            rejected[entry.name] = str(exc)
            continue

        skills[info.name] = info

    return SkillCatalog(
        skills=skills,
        rejected=rejected
    )


def select_skill(
    catalog: SkillCatalog,
    requested: str | None = None
) -> dict:

    if requested is None:

        name = DEFAULT_SKILL
        mode = 'default'
        reason = 'Configured default Skill'

    else:

        name = requested
        mode = 'manual'
        reason = 'Explicit Skill selection'

    if (
        not isinstance(name, str)
        or name not in catalog.skills
    ):

        available = ', '.join(
            catalog.skills
        ) or 'none'

        raise ValueError(
            f'Unknown or invalid Skill: {name!r}. '
            f'Available Skills: {available}'
        )

    info = catalog.skills[name]

    return {
        'selected': info.name,
        'mode': mode,
        'reason': reason,
        'path': info.path
    }


def suggest_skills(
    catalog: SkillCatalog,
    issue: dict | None
) -> dict:

    issue = issue or {}

    text = ' '.join(
        issue.get(field, '')
        for field in ('title', 'symptoms')
        if isinstance(issue.get(field), str)
    )

    text = text.casefold().replace('_', ' ')

    matches = {}

    for name, pattern in SKILL_RULES.items():

        if name not in catalog.skills:
            continue

        keywords = re.findall(
            pattern,
            text
        )

        reasons = [
            f'Keyword: {keyword}'
            for keyword in dict.fromkeys(keywords)
        ]

        if (
            name == 'job-pr-review'
            and isinstance(issue.get('pr'), dict)
        ):
            reasons.append(
                'PR metadata is present'
            )

        if reasons:
            matches[name] = reasons

    if len(matches) == 1:
        status = 'unique'

    elif matches:
        status = 'ambiguous'

    else:
        status = 'no_match'

    return {
        'status': status,
        'candidates': [
            {
                'name': name,
                'reasons': reasons
            }
            for name, reasons in matches.items()
        ],
        'available': list(catalog.skills)
    }