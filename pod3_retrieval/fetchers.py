"""
Per-route fact fetchers; turns a routed Question into Evidence. 
Enters through the EvidenceBuilder class, and takes in normalized course IDs.
"""

from __future__ import annotations
from datetime import date
from typing import Iterable, Optional, Protocol
from contract import Course, Requirement
from evidence import Evidence, EvidenceBuilder

class RecordStore(Protocol):
    """What the fetchers need from the data layer"""
 
    def get_course(self, course_id: str) -> Optional[Course]:
        pass
   
    def get_requirement(self, requirement_id: str) -> Optional[Requirement]: 
        pass


def fetch_lookup(store: RecordStore, course_ids: Iterable[str] = (), 
                     requirement_ids: Iterable[str] = (), *, today: Optional[date] = None,
                     ) -> Evidence:
    """Exact lookups for the 'lookup route', for both courses and requirements.
    Found course -> course fact (+ prerequisite note, if any)
    Found requirement -> structured rule fact + unverified fact found per text node
    Not found -> warning, comes with no fact"""
        
    b = EvidenceBuilder("lookup", today=today)
        
    for cid in course_ids:
        course = store.get_course(cid)
        if course is None:
            b.warn("not_found", f"No course record found for {cid}.", cid)
            continue
        b.add_course(course)
        b.add_prereqs(course)

    for rid in requirement_ids:
        req = store.get_requirement(rid)
        if req is None:
            b.warn("not_found", f"No requirement record found for {rid}.", rid)
            continue
        b.add_requirement(req)
    
    return b.build()