export interface UserInfo {
  id: string;
  email: string;
  full_name: string;
  role: string;
  permissions?: Record<string, boolean>;
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  payroll_authorized?: boolean;
}

export interface GlobalFilters {
  start_date?: string;
  end_date?: string;
  department_id?: string;
  location_id?: string;
  job_role?: string;
  employment_type?: string;
  recruitment_source?: string;
  employee_status?: string;
}

export interface FilterOptions {
  departments: { id: string; name: string }[];
  locations: { id: string; name: string }[];
  job_roles: string[];
  employment_types: string[];
  employee_statuses: string[];
  recruitment_sources: string[];
}

export type PageKey =
  | 'overview'
  | 'workforce'
  | 'recruitment'
  | 'attendance'
  | 'attrition'
  | 'planning'
  | 'training'
  | 'sources'
  | 'sql-lab';
