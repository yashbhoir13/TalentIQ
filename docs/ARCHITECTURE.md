# TalentIQ Architecture

## Database Schema (28 Core Tables + Support Tables)

All tables use UUID primary keys, timezone-aware timestamps, foreign keys, indexes, and strict `organization_id` scoping (except global `roles`, `labour_market_benchmarks`, and public benchmark ML rows where `data_scope = 'public_historical'`).

### Core & Governance
- `organizations`, `roles`, `users`, `departments`, `locations`, `organization_api_keys`, `audit_logs`

### Workforce, Attendance, Leave & Training
- `shifts`, `employees`, `employment_history`, `attendance_records`, `leave_records`, `exit_records`, `training_programs`, `training_participation`, `workforce_events`

### Recruitment (Greenhouse Harvest v3)
- `job_positions`, `candidates`, `applications`, `recruitment_stages`, `interviews`, `offers`

### ML, Forecasting & Integration Ops
- `model_versions`, `model_evaluations`, `attrition_predictions`, `workforce_forecasts`, `provider_connections`, `ingestion_logs`, `data_sync_status`, `labour_market_benchmarks`

### Analytical Reporting Views (SQL Lab & Power BI)
- `vw_workforce_headcount`
- `vw_department_summary`
- `vw_recruitment_funnel`
- `vw_recruitment_sources`
- `vw_attendance_summary`
- `vw_leave_utilization`
- `vw_attrition_history`
- `vw_training_summary`
- `vw_powerbi_workforce_snapshot`
