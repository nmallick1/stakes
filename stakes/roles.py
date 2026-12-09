"""Team roles. Roles are data, so adding a specialist is a one-line change, not a new class."""
from dataclasses import dataclass
from typing import Sequence

from .rubric import Rubric


@dataclass(frozen=True)
class Role:
    name: str
    mandate: str
    owns: frozenset[str]  # rubric criterion ids this role is accountable for
    # Lessons from past challenges for the criteria this role owns (see memory.py).
    checklist: tuple[str, ...] = ()


def team_for(rubric: Rubric) -> tuple[Role, ...]:
    """A standing team for any rubric, e.g. one designed on the fly: one specialist per criterion.
    The doer still staffs each attempt itself, starting from this."""
    def mandate(criterion) -> str:
        if criterion.id == rubric.disclosure_criterion:
            return "Find the risks, limits and blind spots the other reviewers missed, so they are fixed or disclosed."
        standard = f", per {criterion.standard}" if criterion.standard else ""
        return f"Make sure the work meets '{criterion.label}'{standard}; report every gap with its severity."
    return tuple(Role(c.id, mandate(c), frozenset({c.id})) for c in rubric.criteria)


def validate_roles(roles: Sequence[Role], rubric: Rubric) -> None:
    """Role names are unique, and every role is accountable for at least one of the rubric's criteria."""
    names = [role.name for role in roles]
    if len(names) != len(set(names)):
        raise ValueError(f"role names must be unique, got {names}")
    for role in roles:
        if not role.owns or not role.owns <= set(rubric.ids):
            raise ValueError(f"role {role.name!r} must own one or more of rubric {rubric.name!r}'s criteria "
                             f"{sorted(rubric.ids)}, got {sorted(role.owns)}")


def uncovered(team: Sequence[Role], rubric: Rubric) -> frozenset[str]:
    """Criteria no role owns: nobody reviews them, so they are guaranteed blind spots."""
    return frozenset(rubric.ids) - {criterion for role in team for criterion in role.owns}


def validate_team(team: Sequence[Role], rubric: Rubric) -> None:
    """A complete team: valid roles that together own every criterion."""
    validate_roles(team, rubric)
    if not team or uncovered(team, rubric):
        raise ValueError(f"team does not fit rubric {rubric.name!r}: unowned criteria "
                         f"{sorted(uncovered(team, rubric))}")


def combine(*roles: Role) -> Role:
    """One agent acting in several roles: merged mandates, owned criteria and checklists, so it is
    briefed on the lessons of every role it covers. Trades independent perspectives for fewer agents."""
    if not roles:
        raise ValueError("combine needs at least one role")
    return Role("+".join(role.name for role in roles),
                "\n".join(role.mandate for role in roles),
                frozenset().union(*(role.owns for role in roles)),
                tuple(dict.fromkeys(item for role in roles for item in role.checklist)))
