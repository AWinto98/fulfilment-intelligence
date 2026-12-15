"""Shared deterministic routing for import and briefing validation."""


def route_action(ambiguous, seller_count, approved, handoff):
    if ambiguous:
        return "Uncertain milestone evidence; manual review"
    if seller_count == 0:
        return "Missing seller association; manual review"
    if seller_count > 1:
        return "Multiple sellers with order-level milestones; manual review"
    if approved is None:
        return "No approval recorded by cutoff; manual review"
    if handoff is not None:
        return "Recorded carrier handoff; carrier follow-up"
    return "Approved with no recorded carrier handoff; seller follow-up"
