import { useState } from 'react';
import { api, type DayItem, type Messages, type Today } from '../api';
import type { PageKey } from '../components/Dock';
import { useDataChanged, useDataVersion, useShowReply } from '../replies';
import { clock, hhmm, remember, useLoad } from '../util';
import { PageState } from './PageState';

function kindText(it: DayItem): string {
  const range = `${hhmm(it.start)}–${hhmm(it.end)}`;
  const parts: string[] = [];
  if (it.type === 'class') parts.push('Học', ...(it.room ? [`phòng ${it.room}`] : []));
  else if (it.type === 'busy') parts.push('Bận');
  else if (it.type === 'work') parts.push('Làm deadline', ...(it.due_text ? [`hạn ${it.due_text}`] : []));
  else if (it.type === 'study') parts.push('Học theo lộ trình');
  else parts.push('Việc từ từ');
  if (it.status === 'projected') parts.push('dự kiến, chưa duyệt');
  return `${parts.join(' · ')} · ${range}`;
}

function suffix(it: DayItem): string {
  if (it.status === 'done') return ' · đã làm';
  if (it.status === 'missed') return ' · bỏ lỡ';
  if (it.status === 'projected') return ' · dự kiến';
  return '';
}

function rowTitle(it: DayItem): string {
  if (it.type === 'class') return `Học ${it.title}`;
  return it.title;
}

export function TodayPage({ onNavigate }: { onNavigate: (p: PageKey) => void }) {
  const version = useDataVersion();
  const changed = useDataChanged();
  const show = useShowReply();
  const t = useLoad(() => api.get<Today>('/api/today'), [version], 60_000);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(() => remember('souler.suggest.hidden') || '');

  async function act(fn: () => Promise<Messages>, title = 'Souler') {
    setBusy(true);
    try {
      const r = await fn();
      show(r.messages, title);
      changed();
    } catch (e) {
      show([{ text: (e as Error).message, by: '', buttons: [], card: null }]);
    } finally {
      setBusy(false);
    }
  }

  if (!t.data) return <PageState loaded={t} />;
  const d = t.data;
  const focus = d.focus;
  const it = focus?.item;
  const nextItem = d.next;
  const hasProjected = d.items.some((x) => x.status === 'projected');
  const sugg = d.suggestion && hidden !== `${d.date}|${d.suggestion.title}` ? d.suggestion : null;
  const canMark =
    it && (it.type === 'work' || it.type === 'todo' || it.type === 'study') && it.status === 'approved' && it.id != null;

  return (
    <div className="page-inner today">
      <div className="row2">
        <section aria-labelledby="t-now" className="surface today-now">
          <div className="today-now-top">
            <span className="muted">{d.date_label}</span>
            {focus?.mode === 'now' && <span className="chip-hot">Đang diễn ra</span>}
            {focus?.mode === 'next' && <span className="chip">Sắp tới</span>}
          </div>
          <div className="today-now-main">
            <h1 id="t-now" className="today-title">{it ? it.title : 'Hôm nay không còn mục nào'}</h1>
            <span className="today-sub">
              {it ? kindText(it) : 'Lịch học, giờ bận và khung làm việc của hôm nay đã qua hết.'}
            </span>
            {canMark && (
              <div className="today-actions">
                <button className="btn in sm" disabled={busy}
                  onClick={() => act(() => api.post<Messages>(`/api/blocks/${it!.id}/done`))}>Đã làm</button>
                <button className="btn ghost sm" disabled={busy}
                  onClick={() => act(() => api.post<Messages>(`/api/blocks/${it!.id}/missed`))}>Bỏ lỡ</button>
              </div>
            )}
          </div>
          {focus && (
            <div className="today-now-bottom">
              <div className="today-count">
                <span className="mono today-clock">{focus.remaining_min >= 60 ? clock(focus.remaining_min) : focus.remaining_min}</span>
                <span className="muted small">
                  {focus.mode === 'now'
                    ? focus.remaining_min >= 60 ? 'giờ còn lại' : 'phút còn lại'
                    : focus.remaining_min >= 60 ? 'giờ nữa thì bắt đầu' : 'phút nữa thì bắt đầu'}
                </span>
              </div>
              {nextItem && (
                <div className="today-next">
                  <span className="muted small">Tiếp theo</span>
                  <span className="today-next-title"><span className="mono">{hhmm(nextItem.start)}</span> {nextItem.title}</span>
                </div>
              )}
            </div>
          )}
          {focus?.mode === 'now' && (
            <div className="bar today-bar"><span style={{ width: `${Math.round(focus.progress * 100)}%` }} /></div>
          )}
        </section>

        <section aria-labelledby="t-day" className="surface today-day">
          <div className="today-day-head">
            <h2 id="t-day" className="surface-label">Cả ngày</h2>
            <span className="muted small">{d.counts.total} mục · {d.counts.done} đã xong</span>
          </div>
          {d.items.length === 0 && <p className="empty">Hôm nay chưa có gì trong lịch.</p>}
          <ol className="timeline">
            {d.items.map((x, i) => {
              const state = x.now ? 'now' : x.past || x.status === 'done' ? 'past' : 'next';
              return (
                <li key={`${x.start}-${i}`} className={`tl-row ${state}`}>
                  <span className="tl-rail" aria-hidden="true">
                    <span className="tl-dot" />
                    {i < d.items.length - 1 && <span className="tl-line" />}
                  </span>
                  <span className="tl-time mono">{hhmm(x.start)}</span>
                  <span className="tl-title">
                    {rowTitle(x)}
                    <span className={x.status === 'missed' ? 'warn' : 'faint'}>{suffix(x)}</span>
                  </span>
                </li>
              );
            })}
          </ol>
          <div className="today-day-foot">
            {hasProjected && d.plan_state !== 'approved' && (
              <button className="btn in sm" disabled={busy}
                onClick={() => act(() => api.post<Messages>('/api/plan', { day: d.date }), 'Lịch hôm nay')}>
                Duyệt lịch hôm nay
              </button>
            )}
            <button className="link-btn" onClick={() => onNavigate('week')}>Xem cả tuần</button>
          </div>
        </section>
      </div>

      <div className="sunk-row">
        <section aria-labelledby="t-dl" className="today-dl">
          <h2 id="t-dl" className="label">Deadline sắp tới</h2>
          {d.deadlines.length === 0 && <p className="empty">Chưa có deadline nào.</p>}
          <div className="today-dl-list">
            {d.deadlines.slice(0, 3).map((x) => (
              <button key={x.id} className="today-dl-item" onClick={() => onNavigate('deadline')}>
                <span className={x.warn ? '' : 'dim'}>{x.title}</span>
                <span className={`small ${x.warn ? 'warn' : 'faint'}`}>{x.left} · {x.progress}</span>
              </button>
            ))}
          </div>
        </section>
        <section aria-labelledby="t-sg" className="today-sg">
          <h2 id="t-sg" className="label">Gợi ý</h2>
          {sugg ? (
            <>
              <p className="dim today-sg-text">{sugg.text}</p>
              <div className="today-sg-actions">
                <button className="btn sm" disabled={busy}
                  onClick={() => act(() => api.post<Messages>('/api/plan', { day: d.date, replan: true }), 'Lịch hôm nay')}>
                  Xếp vào
                </button>
                <button className="btn ghost sm" onClick={() => {
                  const key = `${d.date}|${sugg.title}`;
                  remember('souler.suggest.hidden', key);
                  setHidden(key);
                }}>Để sau</button>
              </div>
            </>
          ) : (
            <p className="empty">Chưa có gợi ý nào lúc này.</p>
          )}
        </section>
      </div>
    </div>
  );
}
