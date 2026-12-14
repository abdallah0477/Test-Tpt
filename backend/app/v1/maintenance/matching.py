"""The one scoring function that compares two fingerprints (AD-11). Pure code, no model call.

Accessible name and label are compared by text similarity, the other fields by equality. A field
counts only when at least one side has it, so the score is the weighted share of what either
element has that the two agree on.
"""

from difflib import SequenceMatcher

from contracts import FieldDifference, Finding, Fingerprint

WEIGHTS = {
    "accessible_name": 0.25,
    "id": 0.2,
    "label": 0.15,
    "data_testid": 0.15,
    "name": 0.1,
    "container": 0.1,
    "type": 0.05,
}
TEXT_FIELDS = ("accessible_name", "label")


def _similarity(old: str, new: str) -> float:
    a, b = (" ".join(x.split()).casefold() for x in (old, new))
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def score(old: Fingerprint, new: Fingerprint) -> float:
    """0 to 1, rounded to 4 decimals; 0 when neither side has a compared field."""
    total = agreed = 0.0
    for field, weight in WEIGHTS.items():
        a, b = getattr(old, field), getattr(new, field)
        if not a and not b:
            continue
        total += weight
        if a and b:
            agreed += weight * (_similarity(a, b) if field in TEXT_FIELDS else float(a == b))
    return round(agreed / total, 4) if total else 0.0


def same_kind(old: Finding, new: Finding) -> bool:
    """Whether `new` can be a candidate: the same role, or the same tag and type without a role."""
    a, b = old.fingerprint, new.fingerprint
    if a.role or b.role:
        return a.role == b.role
    return (a.tag, a.type) == (b.tag, b.type)


def differences(old: Fingerprint, new: Fingerprint) -> list[FieldDifference]:
    """The compared fields whose values differ."""
    return [
        FieldDifference(field=field, old=getattr(old, field), new=getattr(new, field))
        for field in WEIGHTS
        if (getattr(old, field) or None) != (getattr(new, field) or None)
    ]
