from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass
class AnalyticsFilter:
    organization_id: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    department_id: Optional[str] = None
    job_role: Optional[str] = None
    employment_type: Optional[str] = None
    location_id: Optional[str] = None
    recruitment_source: Optional[str] = None
    employee_status: Optional[str] = None
