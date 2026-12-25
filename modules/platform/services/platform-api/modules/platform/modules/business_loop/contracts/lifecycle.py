"""Existing module contract declarations, preserved during ownership migration."""

REQUIREMENT_STATUSES = ("draft", "approved", "verified", "rejected")

DEFECT_SEVERITIES = ("critical", "major", "minor")

DEFECT_TRANSITIONS = {
    "open": {"fixing", "wontfix"},
    "fixing": {"fixed", "open", "wontfix"},
    "fixed": {"retesting", "open"},
    "retesting": {"closed", "open"},
    "closed": set(),
    "wontfix": set(),
}

OPEN_DEFECT_STATUSES = ("open", "fixing", "fixed", "retesting")

