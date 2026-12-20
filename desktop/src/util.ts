import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './api';

// ------------------------------------------------------------------ thời gian
/** "2026-12-28T13:00+07:00" -> "13:00" (giờ trong chuỗi ISO, đúng múi giờ của Souler). */
export function hhmm(iso: string): string {
  const m = /T(\d{2}):(\d{2})/.exec(iso);
  return m ? `${m[1]}:${m[2]}` : '';
}

/** Phút từ đầu ngày, theo giờ ghi trong chuỗi ISO. */
export function minuteOfDay(iso: string): number {
  const m = /T(\d{2}):(\d{2})/.exec(iso);
  return m ? Number(m[1]) * 60 + Number(m[2]) : 0;
}

export function isoDate(iso: string): string {
  return iso.slice(0, 10);
}

/** 70 -> "1 giờ 10", 45 -> "45 phút". */
export function fmtMinutes(min: number): string {
  const m = Math.max(0, Math.round(min));
  const h = Math.floor(m / 60);
  const r = m % 60;
  if (!h) return `${r} phút`;
  return r ? `${h} giờ ${r}` : `${h} giờ`;
}

/** Đồng hồ đếm ngược "1:10" (giờ:phút). */
export function clock(min: number): string {
  const m = Math.max(0, Math.round(min));
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`;
}

/** "6 giờ", "1 giờ 30", "90 phút", "1.5h", "2h15", "45" (phút) -> số phút; không hiểu -> null. */
export function parseEffort(text: string): number | null {
  const t = text.trim().toLowerCase().replace(',', '.');
  if (!t) return 0;
  if (/^\d+$/.test(t)) return Number(t);
  let m = /^(\d+(?:\.\d+)?)\s*(h|giờ|tiếng)\s*(\d+)?\s*(m|phút)?$/.exec(t);
  if (m) return Math.round(Number(m[1]) * 60 + (m[3] ? Number(m[3]) : 0));
  m = /^(\d+)\s*(m|p|phút)$/.exec(t);
  if (m) return Number(m[1]);
  return null;
}

export function fmtEffortInput(min: number): string {
  return min ? fmtMinutes(min) : '';
}

const OFFSET_RE = /^(\d+)\s*([dhm])$/;
export function offsetLabel(o: string): string {
  const m = OFFSET_RE.exec(o.trim().toLowerCase());
  if (!m) return o;
  const unit = { d: 'ngày', h: 'giờ', m: 'phút' }[m[2] as 'd' | 'h' | 'm'];
  return `${m[1]} ${unit}`;
}
export function offsetMinutes(o: string): number {
  const m = OFFSET_RE.exec(o.trim().toLowerCase());
  if (!m) return 0;
  return Number(m[1]) * { d: 1440, h: 60, m: 1 }[m[2] as 'd' | 'h' | 'm'];
}
export function isOffset(o: string): boolean {
  return OFFSET_RE.test(o.trim().toLowerCase());
}

/** Bỏ biểu tượng đầu nhãn model: "🧠 Sonnet 5.5" -> "Sonnet 5.5", "⚙️ Souler" -> "". */
export function modelFrom(by: string): string {
  const t = by.replace(/^[^\p{L}\p{N}]+/u, '').trim();
  return t === 'Souler' ? '' : t;
}

export function addDays(isoDay: string, n: number): string {
  const [y, mo, d] = isoDay.split('-').map(Number);
  const dt = new Date(Date.UTC(y, mo - 1, d + n));
  return dt.toISOString().slice(0, 10);
}

// ------------------------------------------------------------------ tải dữ liệu
export type Loaded<T> = {
  data: T | null;
  error: string;
  offline: boolean;
  loading: boolean;
  reload: () => Promise<void>;
};

/** Tải dữ liệu, tự tải lại mỗi `everyMs` và khi cửa sổ hiện lên lại. */
export function useLoad<T>(fetcher: () => Promise<T>, deps: unknown[], everyMs = 0): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [offline, setOffline] = useState(false);
  const [loading, setLoading] = useState(true);
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;

  const reload = useCallback(async () => {
    try {
      const d = await fetchRef.current();
      setData(d);
      setError('');
      setOffline(false);
    } catch (e) {
      const err = e as ApiError;
      setError(err.message);
      setOffline(!!err.offline);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    const off = window.souler?.onShown(() => void reload());
    let timer: number | undefined;
    if (everyMs > 0) {
      timer = window.setInterval(() => {
        if (document.visibilityState === 'visible') void reload();
      }, everyMs);
    }
    return () => {
      off?.();
      if (timer) window.clearInterval(timer);
    };
  }, [reload, everyMs]);

  return { data, error, offline, loading, reload };
}

/** Đọc / ghi localStorage an toàn (có thể bị chặn hoặc trống). */
export function remember(key: string, value?: string): string | null {
  try {
    if (value === undefined) return window.localStorage.getItem(key);
    window.localStorage.setItem(key, value);
  } catch {
    /* không sao */
  }
  return null;
}
