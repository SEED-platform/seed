export type ProgressStatus =
  | 'not-started'
  | 'waiting'
  | 'parsing'
  | 'running'
  | 'in-progress'
  | 'completed'
  | 'failed'
  | 'success'
  | 'warning'
  | 'error'

export type ProgressResponse = {
  func_name: string;
  message: object | string | null;
  progress: number;
  progress_key: string;
  stacktrace: string | null;
  status: ProgressStatus;
  status_message: string;
  summary: string | null;
  total: number | null;
  unique_id: number | string;
  total_records?: number;
  completed_records?: number;
  skipped_type_units?: SkippedTypeUnit[];
}

// Meter readings that a Portfolio Manager import skipped because SEED has no conversion factor for their type and unit
export type SkippedTypeUnit = {
  type: string;
  unit: string;
  count: number;
}

export type FullProgressResponse = {
  progress?: ProgressResponse;
  progress_key?: string;
  status?: string;
  errors?: unknown;
  message?: string;
}

export type SubProgressResponse = {
  progress_data: ProgressResponse;
  sub_progress_data: ProgressResponse;
}
