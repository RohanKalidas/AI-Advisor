"""Compatibility shim: the uAchieve parser moved to pod4_audit_plan/uachieve_parser.py.

Kept only so app/main.py's current import keeps working until main.py is switched over; delete this file then."""
from pod4_audit_plan.uachieve_parser import (UAchieveParser, UnsupportedAuditError, looks_like_uachieve,  # noqa: F401
                                             parse_uachieve, pdf_to_text)
