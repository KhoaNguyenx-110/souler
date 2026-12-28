import { useMemo, useState } from 'react';
import { api, type DayItem, type Messages, type Week } from '../api';
import { Icon } from '../components/Icon';
import { useDataChanged, useDataVersion, useShowReply } from '../replies';
import { addDays, fmtMinutes, hhmm, minuteOfDay, useLoad } from '../util';
import { PageState } from './PageState';

const PX = 38; // px mỗi giờ

function evClass(it: DayItem): string {
  if (it.now && it.status !== 'missed') return 'ev now';
  if (it.status === 'done') return 'ev done';
  if (it.status === 'missed') return 'ev missed';
  if (it.status === 'projected') return 'ev projected';
  return `ev ${it.type}`;
}

function kindLine(it: DayItem): string {
  const base = {
    class: 'Lịch học · từ thời khoá biểu',
    busy: 'Giờ bận khác',
    work: 'Khung làm deadline',
    todo: 'Việc từ từ',
    study: 'Buổi học · lộ trình',
  }[it.type];
  const state = {
    fixed: it.now ? 'đang diễn ra' : '',
    approved: 'đã duyệt',
    done: 'đã đánh dấu làm xong',
    missed: 'bỏ lỡ',
    projected: 'dự kiến, chưa duyệt',
    cancelled: 'đã huỷ',
  }[it.status];
  return [base, state, it.due_text ? `hạn ${it.due_text}` : ''].filter(Boolean).join(' · ');
}

function endMinute(it: DayItem): number {
  const s = minuteOfDay(it.start);
  const e = minuteOfDay(it.end);
  return e <= s ? 24 * 60 : e;
}

export function WeekPage() {
  const version = useDataVersion();
  const changed = useDataChanged();
  const show = useShowReply();
  const [start, setStart] = useState<string>('');
  const w = useLoad(() => api.get<Week>(`/api/week${start ? `?start=${start}` : ''}`), [start, version], 60_000);
  const [sel, setSel] = useState<string>('');
  const [busy, setBusy] = useState(false);

  const range = useMemo(() => {
    let lo = 7 * 60;
    let hi = 23 * 60;
    for (const d of w.data?.days ?? []) {
      for (const it of d.items) {
        lo = Math.min(lo, minuteOfDay(it.start));
        hi = Math.max(hi, endMinute(it));
      }
    }
    return { from: Math.floor(lo / 60), to: Math.min(24, Math.ceil(hi / 60)) };
  }, [w.data]);

  if (!w.data) return <PageState loaded={w} />;
  const d = w.data;
  const hours = Array.from({ length: range.to - range.from }, (_, i) => range.from + i);
  const height = hours.length * PX;
  const top = (min: number) => ((min - range.from * 60) / 60) * PX;
  const nowMin = minuteOfDay(d.now);

  // mục đang chọn (mặc định: khung làm việc kế tiếp)
  let picked: { day: (typeof d.days)[number]; it: DayItem } | null = null;
  const all = d.days.flatMap((day, di) => day.items.map((it, ii) => ({ key: `${di}-${ii}`, day, it })));
  const found = all.find((x) => x.key === sel) ??
    all.find((x) => (x.it.type === 'work' || x.it.type === 'todo' || x.it.type === 'study') && !x.it.past) ?? null;
  if (found) picked = { day: found.day, it: found.it };
  const selKey = found?.key ?? '';

  async function act(path: string, body: object, title = 'Souler') {
    setBusy(true);
    try {
      const r = await api.post<Messages>(path, body);
      show(r.messages, title);
      changed();
    } catch (e) {
      show([{ text: (e as Error).message, by: '', buttons: [], card: null }]);
    } finally {
      setBusy(false);
    }
  }

  const today = d.days.find((x) => x.is_today)?.date ?? d.now.slice(0, 10);
  const tomorrow = addDays(today, 1);

  return (
    <div className="page-inner week">
      <header className="page-head">
        <div className="week-head-left">
          <h1 className="page-title">Lịch tuần</h1>
          <div className="week-nav">
            <button className="btn icon outline" aria-label="Tuần trước" onClick={() => { setSel(''); setStart(addDays(d.start, -7)); }}>
              <Icon name="left" size={14} />
            </button>
            <button className="btn icon outline" aria-label="Tuần sau" onClick={() => { setSel(''); setStart(addDays(d.start, 7)); }}>
              <Icon name="right" size={14} />
            </button>
            <span className="mono soft">{d.range}</span>
            {start && !d.days.some((x) => x.is_today) && (
              <button className="btn ghost sm" onClick={() => { setSel(''); setStart(''); }}>Về tuần này</button>
            )}
          </div>
        </div>
        <div className="week-head-right">
          <div className="week-summary">
            <span className="muted small">{d.summary}</span>
            {d.warnings.map((x) => <span key={x} className="warn small">{x}</span>)}
          </div>
          <button className="btn" disabled={busy}
            onClick={() => act('/api/plan', { day: tomorrow }, 'Lịch ngày mai')}>Lập lịch ngày mai</button>
        </div>
      </header>

      <section aria-label="Lịch 7 ngày" className="surface week-grid-wrap">
        <div className="week-grid">
          <div className="week-days">
            <div className="week-gutter" />
            {d.days.map((day) => (
              <div key={day.date} className={`week-dayhead${day.is_today ? ' today' : ''}`}>
                <span className="small">{day.weekday}</span>
                <span className={day.is_today ? 'day-pill' : 'day-num'}>{day.label.slice(0, 2)}</span>
              </div>
            ))}
          </div>
          <div className="week-body">
            <div className="week-gutter">
              {hours.map((h) => <div key={h} className="week-hour mono">{String(h).padStart(2, '0')}:00</div>)}
            </div>
            {d.days.map((day, di) => (
              <div key={day.date} className="week-col" style={{ height }}>
                {day.items.map((it, ii) => {
                  const key = `${di}-${ii}`;
                  const s = minuteOfDay(it.start);
                  const h = ((endMinute(it) - s) / 60) * PX;
                  const tall = h >= 36;
                  return (
                    <button key={key} type="button" className={`${evClass(it)}${key === selKey ? ' sel' : ''}`}
                      aria-pressed={key === selKey} onClick={() => setSel(key)}
                      style={{ top: top(s), height: Math.max(h - 2, 22), padding: tall ? '4px 7px' : '2px 7px' }}>
                      <span className="ev-title">{it.title}{it.status === 'done' ? ' · xong' : ''}</span>
                      {tall && <span className="ev-range mono">{hhmm(it.start)}–{hhmm(it.end)}</span>}
                    </button>
                  );
                })}
                {day.deadlines.map((m) => {
                  const mm = Math.min(minuteOfDay(m.due), range.to * 60 - 1);
                  const y = Math.min(top(mm), height - 2);
                  const above = y > height - 20;
                  return (
                    <div key={m.id} className="ev-due" style={{ top: y }} aria-hidden="true">
                      <span style={above ? { top: -17 } : { top: 1 }}>Hạn {m.time} · {m.title}</span>
                    </div>
                  );
                })}
                {day.is_today && nowMin >= range.from * 60 && nowMin <= range.to * 60 && (
                  <div className="ev-now" style={{ top: top(nowMin) }} aria-hidden="true"><span /></div>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      <div className="sunk-row">
        <section aria-labelledby="w-sel" className="week-detail">
          <h2 id="w-sel" className="label">Đang chọn</h2>
          {picked ? (
            <div className="week-detail-row">
              <div className="week-detail-text">
                <span className="week-detail-title">{picked.it.title}</span>
                <span className="soft">
                  {picked.day.weekday} {picked.day.label} · {hhmm(picked.it.start)}–{hhmm(picked.it.end)} · {fmtMinutes(picked.it.minutes)}
                </span>
                <span className="muted small">{kindLine(picked.it)}</span>
              </div>
              <div className="week-detail-actions">
                {picked.it.status === 'approved' && picked.it.id != null && (picked.it.type === 'work' || picked.it.type === 'todo' || picked.it.type === 'study') && (
                  <>
                    <button className="btn" disabled={busy} onClick={() => act(`/api/blocks/${picked!.it.id}/done`, {})}>Đã làm</button>
                    <button className="btn" disabled={busy} onClick={() => act(`/api/blocks/${picked!.it.id}/missed`, {})}>Bỏ lỡ</button>
                  </>
                )}
                {picked.it.status === 'projected' && (
                  <button className="btn" disabled={busy}
                    onClick={() => act('/api/plan', { day: picked!.day.date }, `Lịch ${picked!.day.weekday}`)}>
                    Lập lịch ngày này
                  </button>
                )}
              </div>
            </div>
          ) : (
            <p className="empty">Bấm vào một khung trên lịch để xem chi tiết.</p>
          )}
        </section>
        <section aria-labelledby="w-key" className="week-key">
          <h2 id="w-key" className="label">Chú thích</h2>
          <div className="legend">
            <span><i className="sw now" />Đang diễn ra</span>
            <span><i className="sw class" />Học (chừa {d.travel_minutes} phút đi lại)</span>
            <span><i className="sw work" />Khung làm deadline</span>
            <span><i className="sw todo" />Việc từ từ</span>
            <span><i className="sw study" />Buổi học</span>
            <span><i className="sw projected" />Dự kiến, chưa duyệt</span>
            <span><i className="sw busy" />Bận khác</span>
            <span><i className="sw due" />Hạn deadline</span>
          </div>
        </section>
      </div>
    </div>
  );
}
