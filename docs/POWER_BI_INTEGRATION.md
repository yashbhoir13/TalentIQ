# Power BI Integration Guide

TalentIQ exposes anonymized, organization-scoped analytical views suitable for Power BI DirectQuery (PostgreSQL) or scheduled CSV export.

## Option 1: Direct PostgreSQL Connection
Connect Power BI Desktop to the TalentIQ PostgreSQL database using a **read-only reporting role** granted `SELECT` only on the approved `vw_*` views (never raw `employees`, `candidates`, or `provider_connections`):

```sql
CREATE ROLE talentiq_bi_readonly LOGIN PASSWORD 'replace-with-strong-password';
GRANT CONNECT ON DATABASE talentiq TO talentiq_bi_readonly;
GRANT USAGE ON SCHEMA public TO talentiq_bi_readonly;
GRANT SELECT ON
  vw_workforce_headcount,
  vw_department_summary,
  vw_recruitment_funnel,
  vw_recruitment_sources,
  vw_attendance_summary,
  vw_leave_utilization,
  vw_attrition_history,
  vw_training_summary,
  vw_powerbi_workforce_snapshot
TO talentiq_bi_readonly;
```

Always filter Power BI visuals by `organization_id` (or apply Row-Level Security in Power BI).

## Option 2: Authenticated CSV Export API
From the **Analytics & SQL Lab** page or via API:

`GET /api/v1/analytics/export/{view_name}` with header `Authorization: Bearer <token>`.
