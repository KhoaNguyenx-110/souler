import { AlertDialog } from '@base-ui/react/alert-dialog';
import { Toggle } from '@base-ui/react/toggle';
import { ToggleGroup } from '@base-ui/react/toggle-group';
import { useEffect, useState, type FormEvent } from 'react';
import { api, type DeadlineInfo, type DeadlineList, type Messages, type SoulerMessage } from '../api';
import { Icon } from '../components/Icon';
import { SoulerReplies } from '../components/Reply';
import { TimeInput } from '../components/TimeInput';
import { useDataChanged, useDataVersion, useShowReply } from '../replies';
import { fmtEffortInput, isOffset, offsetLabel, offsetMinutes, parseEffort, useLoad } from '../util';
import { PageState } from './PageState';

type Filter = 'active' | 'done' | 'all';
const OFFSET_CHOICES = ['4d', '2d', '1d', '5h', '1h'];

export function DeadlinesPage() {
  const version = useDataVersion();
  const changed = useDataChanged();
  const show = useShowReply();
  const [filter, setFilter] = useState<Filter>('active');
  const list = useLoad(() => api.get<DeadlineList>(`/api/deadlines?status=${filter}`), [filter, version], 60_000);
  const [selId, setSelId] = useState<number | null>(null);
  const [quick, setQuick] = useState('');
  const [quickBusy, setQuickBusy] = useState(false);
  const [quickReply, setQuickReply] = useState<{ id: number; messages: SoulerMessage[] } | null>(null);
  const [quickError, setQuickError] = useState('');

  async function parse(ev: FormEvent) {
    ev.preventDefault();
    const text = quick.trim();
    if (!text) return;
    setQuickBusy(true);
    setQuickError('');
    try {
      const r = await api.post<Messages>('/api/deadlines/parse', { text });
      setQuickReply({ id: Date.now(), messages: r.messages });
      setQuick('');
    } catch (e) {
      setQuickError((e as Error).message);
    } finally {
      setQuickBusy(false);
    }
  }

  async function act(path: string, body: object = {}) {
    try {
      const r = await api.post<Messages>(path, body);
      show(r.messages);
      changed();
    } catch (e) {
      show([{ text: (e as Error).message, by: '', buttons: [], card: null }]);
    }
  }

  const data = list.data;
  const items = data?.items ?? [];
  const active = items.filter((x) => x.status === 'active');
  const hero = filter !== 'done' ? active.find((x) => x.warn) ?? active[0] ?? null : null;
  const rest = items.filter((x) => x !== hero);
  const selected = items.find((x) => x.id === selId && x.status === 'active') ?? (selId === null ? active[0] : undefined) ?? null;

  return (
    <div className="page-inner deadlines">
      <header className="page-head">
        <div className="head-text">
          <h1 className="page-title">Deadline</h1>
          <p className="muted head-sub">
            {data ? `${data.active_count} đang chờ · nhắc trước ${data.offsets_default.map(offsetLabel).join(', ')}` : '\u00a0'}
          </p>
        </div>
        <ToggleGroup className="seg" aria-label="Lọc deadline" value={[filter]}
          onValueChange={(v) => { if (v[0]) { setFilter(v[0] as Filter); setSelId(null); } }}>
          <Toggle className="seg-item" value="active">Đang chờ{data ? ` (${data.active_count})` : ''}</Toggle>
          <Toggle className="seg-item" value="done">Đã xong</Toggle>
          <Toggle className="seg-item" value="all">Tất cả</Toggle>
        </ToggleGroup>
      </header>

      <form className="quick-add" onSubmit={parse}>
        <div className="field quick-field">
          <label htmlFor="quick">Thêm nhanh bằng lời, như nhắn Telegram</label>
          <input id="quick" className="input on-bg" value={quick} disabled={quickBusy}
            placeholder="Ví dụ: Thứ 6 tuần sau 17h nộp báo cáo X, cần khoảng 3 giờ"
            onChange={(e) => setQuick(e.target.value)} />
        </div>
        <button type="submit" className="btn primary quick-btn" disabled={quickBusy || !quick.trim()}>
          {quickBusy ? 'Đang đọc…' : 'Phân tích'}
        </button>
        <p className="faint small quick-help">
          Souler đọc câu bằng Claude rồi hỏi lại (Lưu / Sửa / Bỏ) trước khi lưu, giống trên Telegram.
        </p>
        {quickError && <p className="warn small quick-help">{quickError}</p>}
      </form>
      {quickReply && (
        <div className="quick-reply">
          <SoulerReplies key={quickReply.id} messages={quickReply.messages} onChanged={changed} />
        </div>
      )}

      {!data ? (
        <PageState loaded={list} />
      ) : (
        <div className="row2 dl-row">
          <section aria-label="Danh sách deadline" className="surface dl-list">
            {hero && <Hero d={hero} onSchedule={() => act('/api/plan', { day: data.now.slice(0, 10), replan: true })} />}
            {!hero && items.length === 0 && (
              <p className="empty">{filter === 'done' ? 'Chưa có deadline nào đã xong.' : 'Chưa có deadline nào. Thêm bằng ô phía trên.'}</p>
            )}
            {rest.length > 0 && (
              <ul aria-label={hero ? 'Các deadline khác' : 'Danh sách deadline'} className={`dl-items${hero ? ' after-hero' : ''}`}>
                {rest.map((x) => (
                  <Row key={x.id} d={x} editing={selected?.id === x.id} onEdit={() => setSelId(x.id)}
                    onDone={() => act(`/api/deadlines/${x.id}/done`)} />
                ))}
              </ul>
            )}
            {hero && (
              <div className="hero-actions">
                {selected?.id !== hero.id && <button className="btn ghost sm" onClick={() => setSelId(hero.id)}>Sửa deadline này</button>}
                <button className="btn ghost sm" onClick={() => act(`/api/deadlines/${hero.id}/done`)}>Đánh dấu xong</button>
              </div>
            )}
          </section>
          <EditForm key={selected?.id ?? 'none'} d={selected} onSaved={changed} onDeleted={(msgs) => { show(msgs); setSelId(null); changed(); }} />
        </div>
      )}

      {data && data.recent_done.length > 0 && filter === 'active' && (
        <section aria-labelledby="d-done" className="sunk-row column">
          <h2 id="d-done" className="label">Đã xong gần đây</h2>
          <div className="done-list">
            {data.recent_done.map((x) => (
              <div key={x.id} className="done-item">
                <span className="dim">{x.title}</span>
                <span className="faint small">{x.progress}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function Hero({ d, onSchedule }: { d: DeadlineInfo; onSchedule: () => void }) {
  const chip = d.state === 'overdue' ? 'Quá hạn' : d.state === 'unscheduled' || d.state === 'no_effort' ? 'Chưa có trong lịch'
    : d.state === 'partly' ? 'Còn phần chưa xếp' : '';
  const left = d.left.replace(/^còn\s+/, '');
  return (
    <div className="hero">
      <div className="hero-top">
        <h2 className="surface-label">Gần nhất</h2>
        {chip && d.warn && <span className="chip-warn">{chip}</span>}
      </div>
      <div className="hero-name">
        <span className="hero-title">{d.title}</span>
        <span className="soft">{[d.notes, d.effort_text ? `cần khoảng ${d.effort_text}` : ''].filter(Boolean).join(' · ')}</span>
      </div>
      <div className="hero-count">
        <div className="hero-left">
          <span className="hero-big">{d.state === 'overdue' ? 'Đã quá hạn' : left}</span>
          <span className="muted small">{d.state === 'overdue' ? '' : 'còn lại · '}hạn <span className="soft">{d.due_text}</span></span>
        </div>
        {(d.state === 'unscheduled' || d.state === 'partly') && (
          <div className="hero-sched">
            <span className={d.warn ? 'warn small' : 'muted small'}>{d.progress}</span>
            <button className="btn in" onClick={onSchedule}>Xếp vào lịch</button>
          </div>
        )}
      </div>
      <div className="bar"><span style={{ width: `${d.pct}%` }} /></div>
    </div>
  );
}

function Row({ d, editing, onEdit, onDone }: { d: DeadlineInfo; editing: boolean; onEdit: () => void; onDone: () => void }) {
  return (
    <li className={`dl-item${editing ? ' editing' : ''}`}>
      <div className="dl-name">
        <span className={`dl-title${d.status !== 'active' ? ' dim' : ''}`}>{d.title}</span>
        {d.notes && <span className="muted small">{d.notes}</span>}
      </div>
      <div className="dl-due">
        <span className="soft small">{d.due_short}</span>
        <span className={`small ${d.warn ? 'warn' : 'muted'}`}>{d.status === 'active' ? d.left : ''}</span>
      </div>
      <div className="dl-prog">
        <div className="bar"><span style={{ width: `${d.pct}%` }} /></div>
        <span className={`small ${d.warn ? 'warn' : 'muted'}`}>{d.progress}</span>
      </div>
      <div className="dl-acts">
        {d.status === 'active' && (editing ? <span className="small soft">Đang sửa</span> : (
          <>
            <button className="btn icon" aria-label={`Đánh dấu xong: ${d.title}`} onClick={onDone}><Icon name="check" size={15} stroke={2.2} /></button>
            <button className="btn icon" aria-label={`Sửa: ${d.title}`} onClick={onEdit}><Icon name="edit" size={15} /></button>
          </>
        ))}
      </div>
    </li>
  );
}

function EditForm({ d, onSaved, onDeleted }: {
  d: DeadlineInfo | null;
  onSaved: () => void;
  onDeleted: (msgs: SoulerMessage[]) => void;
}) {
  const init = () => ({
    title: d?.title ?? '',
    date: d?.due.slice(0, 10) ?? '',
    time: d?.due.slice(11, 16) ?? '',
    effort: fmtEffortInput(d?.effort_min ?? 0),
    notes: d?.notes ?? '',
    offsets: d?.offsets ?? [],
  });
  const [f, setF] = useState(init);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [confirmDel, setConfirmDel] = useState(false);
  const [newOffset, setNewOffset] = useState('');
  useEffect(() => setMsg(''), [f]);

  if (!d) {
    return (
      <section className="surface dl-form empty-form" aria-label="Sửa deadline">
        <p className="empty">Chọn một deadline (nút bút chì) để sửa.</p>
      </section>
    );
  }

  const choices = [...new Set([...OFFSET_CHOICES, ...f.offsets])].sort((a, b) => offsetMinutes(b) - offsetMinutes(a));

  async function save(ev: FormEvent) {
    ev.preventDefault();
    setErr('');
    const effort = parseEffort(f.effort);
    if (effort === null) return setErr('Thời gian cần làm: ghi kiểu "6 giờ", "1 giờ 30" hoặc "90 phút".');
    if (!f.title.trim()) return setErr('Tên không được để trống.');
    if (!f.date || !/^\d{2}:\d{2}$/.test(f.time)) return setErr('Ngày và giờ hạn chưa đúng.');
    if (!f.offsets.length) return setErr('Chọn ít nhất một mốc nhắc.');
    setBusy(true);
    try {
      await api.patch(`/api/deadlines/${d!.id}`, {
        title: f.title, due: `${f.date}T${f.time}`, effort_min: effort, notes: f.notes, offsets: f.offsets,
      });
      setMsg('Đã lưu.');
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      const r = await api.del<Messages>(`/api/deadlines/${d!.id}`);
      setConfirmDel(false);
      onDeleted(r.messages);
    } catch (e) {
      setErr((e as Error).message);
      setConfirmDel(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="surface dl-form" aria-labelledby="h-edit" onSubmit={save}>
      <div className="form-head">
        <h2 id="h-edit" className="surface-label">Sửa deadline</h2>
        <span className="form-title">{d.title}</span>
      </div>
      <div className="field">
        <label htmlFor="f-title">Tên</label>
        <input id="f-title" className="input" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
      </div>
      <div className="field-row">
        <div className="field grow">
          <label htmlFor="f-date">Ngày</label>
          <input id="f-date" className="input mono" type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </div>
        <div className="field w-time">
          <label htmlFor="f-time">Giờ</label>
          <TimeInput id="f-time" className="input mono" value={f.time} onChange={(v) => setF({ ...f, time: v })} />
        </div>
      </div>
      <div className="field">
        <label htmlFor="f-effort">Thời gian cần làm (Souler đoán, bạn sửa)</label>
        <input id="f-effort" className="input" value={f.effort} placeholder="Ví dụ: 6 giờ, 1 giờ 30, 90 phút"
          onChange={(e) => setF({ ...f, effort: e.target.value })} />
      </div>
      <div className="field">
        <span className="field-label" id="f-off-l">Nhắc trước</span>
        <ToggleGroup className="offs" aria-labelledby="f-off-l" multiple value={f.offsets}
          onValueChange={(v) => setF({ ...f, offsets: (v as string[]).sort((a, b) => offsetMinutes(b) - offsetMinutes(a)) })}>
          {choices.map((o) => (
            <Toggle key={o} value={o} className="off-chip">{offsetLabel(o)}</Toggle>
          ))}
          <span className="off-add">
            <label className="sr-only" htmlFor="f-off-new">Thêm mốc nhắc</label>
            <input id="f-off-new" className="input sm off-input" placeholder="+ 3h" value={newOffset}
              onChange={(e) => setNewOffset(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  const o = newOffset.trim().toLowerCase().replace(/\s+/g, '');
                  if (isOffset(o) && !f.offsets.includes(o)) setF({ ...f, offsets: [...f.offsets, o] });
                  setNewOffset('');
                }
              }} />
          </span>
        </ToggleGroup>
        <span className="faint small">Tối đa 5 mốc. Nhắc rơi vào giờ yên tĩnh được dời sớm về tối hôm trước.</span>
      </div>
      <div className="field">
        <label htmlFor="f-notes">Ghi chú</label>
        <textarea id="f-notes" className="input" rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
      </div>
      {err && <p className="warn small">{err}</p>}
      <div className="form-actions">
        <button type="submit" className="btn primary" disabled={busy}>Lưu</button>
        <button type="button" className="btn in" disabled={busy} onClick={() => { setF(init()); setErr(''); }}>Huỷ</button>
        {msg && <span className="soft small">{msg}</span>}
        <AlertDialog.Root open={confirmDel} onOpenChange={setConfirmDel}>
          <AlertDialog.Trigger className="btn danger push-right" disabled={busy}>Xoá deadline</AlertDialog.Trigger>
          <AlertDialog.Portal>
            <AlertDialog.Backdrop className="dialog-backdrop" />
            <AlertDialog.Popup className="dialog">
              <AlertDialog.Title className="dialog-title">Xoá "{d.title}"?</AlertDialog.Title>
              <AlertDialog.Description className="dialog-desc">
                Souler sẽ thôi nhắc và bỏ các khung làm việc chưa tới giờ của deadline này.
              </AlertDialog.Description>
              <div className="dialog-actions">
                <AlertDialog.Close className="btn in">Giữ lại</AlertDialog.Close>
                <button type="button" className="btn primary" disabled={busy} onClick={remove}>Xoá</button>
              </div>
            </AlertDialog.Popup>
          </AlertDialog.Portal>
        </AlertDialog.Root>
      </div>
    </form>
  );
}
