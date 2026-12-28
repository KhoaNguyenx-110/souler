// Gọi cổng nội bộ của Souler qua tiến trình chính (giao diện không thấy mã bí mật).

export type ApiResult<T> = { ok: boolean; status: number; data?: T; error?: string; offline?: boolean };

declare global {
  interface Window {
    souler: {
      api: (method: string, path: string, body?: unknown) => Promise<ApiResult<unknown>>;
      getAutostart: () => Promise<boolean>;
      setAutostart: (on: boolean) => Promise<boolean>;
      info: () => Promise<{ hotkey: string; version: string }>;
      onShown: (cb: () => void) => () => void;
    };
  }
}

export class ApiError extends Error {
  status: number;
  offline: boolean;
  constructor(message: string, status: number, offline = false) {
    super(message);
    this.status = status;
    this.offline = offline;
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (!window.souler) throw new ApiError('Không chạy trong app Souler.', 0, true);
  const r = (await window.souler.api(method, path, body)) as ApiResult<T>;
  if (!r.ok) throw new ApiError(r.error || 'Lỗi không rõ', r.status, !!r.offline);
  return r.data as T;
}

export const api = {
  get: <T>(path: string) => call<T>('GET', path),
  post: <T>(path: string, body?: unknown) => call<T>('POST', path, body ?? {}),
  put: <T>(path: string, body: unknown) => call<T>('PUT', path, body),
  patch: <T>(path: string, body: unknown) => call<T>('PATCH', path, body),
  del: <T>(path: string) => call<T>('DELETE', path),
};

// ------------------------------------------------------------------ kiểu dữ liệu (khớp souler/appviews.py)
export type SoulerButton = { label: string; data: string };
export type DeadlineCard = {
  type: 'deadline';
  title: string;
  due: string;
  due_text: string;
  left: string;
  effort_min: number;
  effort_text: string;
  notes: string;
  assumption: string;
  existing_id: number | null;
  past: boolean;
  offsets: string[];
};
export type MemoryCard = { type: 'memory'; id: number; text: string; kind: string };
export type SoulerMessage = {
  text: string;
  by: string;
  buttons: SoulerButton[];
  card: DeadlineCard | MemoryCard | null;
};
export type Messages = { messages: SoulerMessage[] };

export type DayItem = {
  type: 'class' | 'busy' | 'work' | 'todo' | 'study';
  id: number | null;
  item_kind?: 'deadline' | 'todo' | 'study';
  item_id?: number;
  title: string;
  room?: string;
  start: string;
  end: string;
  status: 'fixed' | 'approved' | 'done' | 'missed' | 'projected' | 'cancelled';
  due_text?: string;
  over_cap?: boolean;
  now: boolean;
  past: boolean;
  minutes: number;
};

export type DeadlineInfo = {
  id: number;
  title: string;
  notes: string;
  due: string;
  due_text: string;
  due_short: string;
  left: string;
  left_hours: number;
  effort_min: number;
  effort_text: string;
  done_min: number;
  planned_min: number;
  unplanned_min: number;
  pct: number;
  state: 'overdue' | 'no_effort' | 'unscheduled' | 'partly' | 'scheduled' | 'done' | string;
  progress: string;
  warn: boolean;
  offsets: string[];
  offsets_text: string[];
  status: string;
};

export type Today = {
  now: string;
  date: string;
  date_label: string;
  items: DayItem[];
  focus: { mode: 'now' | 'next'; item: DayItem; remaining_min: number; progress: number } | null;
  next: DayItem | null;
  counts: { total: number; done: number };
  deadlines: DeadlineInfo[];
  suggestion: { start: string; end: string; minutes: number; title: string; text: string } | null;
  plan_state: string;
};

export type WeekDay = {
  date: string;
  weekday: string;
  short: string;
  label: string;
  is_today: boolean;
  items: DayItem[];
  deadlines: { id: number; title: string; due: string; time: string }[];
  plan_state: string;
};
export type Week = {
  now: string;
  start: string;
  end: string;
  range: string;
  days: WeekDay[];
  scheduled_min: number;
  projected_min: number;
  summary: string;
  warnings: string[];
  travel_minutes: number;
};

export type DeadlineList = {
  now: string;
  items: DeadlineInfo[];
  active_count: number;
  recent_done: DeadlineInfo[];
  offsets_default: string[];
  quiet_hours: string;
  quiet_shift_to: string;
};

export type ChatTurn = {
  id: number;
  role: 'owner' | 'souler';
  text: string;
  at: string;
  via: 'telegram' | 'app' | string;
};
export type ConversationHead = {
  id: number;
  title: string;
  summary: string;
  status: 'open' | 'closed';
  started_at: string | null;
  ended_at: string | null;
  turns: number;
  closed_via: string;
  summarizing: boolean;
};
export type ChatHistory = {
  conversation: ConversationHead | null;
  turns: ChatTurn[];
  past: ConversationHead[];
  waiting: string;
  model: string;
  long_turns: number;
  long_days: number;
};
export type PastConversation = { conversation: ConversationHead; turns: ChatTurn[]; model: string };

export type Status = {
  running: boolean;
  telegram: boolean;
  task_account: string;
  current_task: { id: number; project: string } | null;
  waiting_tasks: { id: number; project: string; status: string }[];
  rate_five_hour_pct: number | null;
  rate_at: number | null;
  rate_five_hour_resets_at: number | null;
  rate_refreshing: boolean;
  deadline_count: number;
};

export type SettingsValues = {
  reminder_offsets: string[];
  quiet_hours: string;
  quiet_shift_to: string;
  brief_time: string;
  plan_time: string;
  block_remind_minutes: number;
  block_max_minutes: number;
  break_minutes: number;
  daily_max_minutes: number;
  travel_minutes: number;
  todo_daily_minutes: number;
  weekly_report_weekday: number;
  weekly_report_time: string;
  suggestions: boolean;
  model: string;
  chat_model: string;
  keep_awake_on_ac: boolean;
};
export type Settings = {
  values: SettingsValues;
  info: { task_account: string; telegram: boolean; config_file: string };
};
