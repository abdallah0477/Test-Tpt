"""Which stored locator of a Finding to use, shared by v1/codegen and v1/maintenance (AD-11)."""

from contracts import Finding, LocatorCandidate


def best_candidate(finding: Finding) -> tuple[LocatorCandidate, bool]:
    """(candidate, unique): best-ranked with match_count == 1, else rank 1 and unique=False.

    The Finding must have at least one locator.
    """
    ranked = sorted(finding.locators, key=lambda c: c.rank)
    for candidate in ranked:
        if candidate.match_count == 1:
            return candidate, True
    return ranked[0], False


def unique_locator(finding: Finding) -> LocatorCandidate | None:
    """The best-ranked locator that matches exactly one element, else None."""
    if not finding.locators:
        return None
    candidate, unique = best_candidate(finding)
    return candidate if unique else None
