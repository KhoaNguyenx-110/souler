import { useState, type FormEvent } from 'react';
import { api, type DeadlineCard, type MemoryCard, type Messages, type SoulerMessage } from '../api';
import { modelFrom } from '../util';
import { Icon } from './Icon';
import { RichText } from './RichText';

const PRIMARY = new Set(['Lưu', 'Duyệt', 'Đồng ý', 'Xong rồi', 'Đã làm', 'Tạo git rồi làm', 'Vẫn làm', 'Tiếp tục']);
const GHOST = new Set(['Bỏ', 'Bỏ qua', 'Huỷ', 'Từ chối', 'Kết thúc', 'Bỏ lỡ', 'Quên đi']);

function btnClass(label: string): string {
  if (PRIMARY.has(label)) return 'btn primary';
  if (GHOST.has(label)) return 'btn ghost';
  return 'btn in';
}

type Entry = { msg: SoulerMessage; used: string | null };

/**
 * Một chuỗi tin của Souler (trả lời một yêu cầu). Bấm nút thì gửi lại cho Souler (như bấm nút trên Telegram),
 * tin trả lời được nối tiếp bên dưới. Bấm "Sửa" thì hiện ô để nhắn phần cần sửa.
 */
export function SoulerReplies({ messages, onChanged, compact = false }: {
  messages: SoulerMessage[];
  onChanged?: () => void;
  compact?: boolean;
}) {
  const [entries, setEntries] = useState<Entry[]>(() => messages.map((m) => ({ msg: m, used: null })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [askEdit, setAskEdit] = useState(false);
  const [editText, setEditText] = useState('');

  async function press(index: number, label: string, data: string) {
    setBusy(true);
    setError('');
    setEntries((es) => es.map((e, i) => (i === index ? { ...e, used: label } : e)));
    try {
      const r = await api.post<Messages>('/api/callback', { data });
      setEntries((es) => [...es, ...r.messages.map((m) => ({ msg: m, used: null }))]);
      setAskEdit(label === 'Sửa');
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
      setEntries((es) => es.map((x, i) => (i === index ? { ...x, used: null } : x)));
    } finally {
      setBusy(false);
    }
  }

  async function sendEdit(ev: FormEvent) {
    ev.preventDefault();
    const text = editText.trim();
    if (!text) return;
    setBusy(true);
    setError('');
    try {
      const r = await api.post<Messages>('/api/chat', { text });
      setEntries((es) => [...es, ...r.messages.map((m) => ({ msg: m, used: null }))]);
      setEditText('');
      setAskEdit(false);
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`replies${compact ? ' compact' : ''}`}>
      {entries.map((e, i) => (
        <MessageView key={i} entry={e} busy={busy} onPress={(label, data) => press(i, label, data)} />
      ))}
      {askEdit && (
        <form className="edit-ask" onSubmit={sendEdit}>
          <label className="sr-only" htmlFor="edit-ask">Phần cần sửa</label>
          <input id="edit-ask" className="input" autoFocus value={editText} disabled={busy}
            placeholder='Ví dụ: "đổi sang 17h" hoặc "cần khoảng 3 giờ"' onChange={(ev) => setEditText(ev.target.value)} />
          <button className="btn primary" type="submit" disabled={busy || !editText.trim()}>Gửi</button>
        </form>
      )}
      {busy && <p className="replies-busy">Souler đang xử lý…</p>}
      {error && <p className="replies-error">{error}</p>}
    </div>
  );
}

function Buttons({ entry, busy, onPress }: { entry: Entry; busy: boolean; onPress: (l: string, d: string) => void }) {
  const { msg, used } = entry;
  if (!msg.buttons.length) return null;
  if (used) return <p className="reply-used">→ {used}</p>;
  return (
    <div className="reply-buttons">
      {msg.buttons.map((b) => (
        <button key={b.data} type="button" className={btnClass(b.label)} disabled={busy} onClick={() => onPress(b.label, b.data)}>
          {b.label}
        </button>
      ))}
    </div>
  );
}

function MessageView({ entry, busy, onPress }: { entry: Entry; busy: boolean; onPress: (l: string, d: string) => void }) {
  const { msg } = entry;
  if (msg.card?.type === 'deadline') return <DeadlineCardView card={msg.card} entry={entry} busy={busy} onPress={onPress} />;
  if (msg.card?.type === 'memory') return <MemoryChip card={msg.card} entry={entry} busy={busy} onPress={onPress} />;
  return (
    <div className="reply-msg">
      <RichText text={msg.text} />
      <Buttons entry={entry} busy={busy} onPress={onPress} />
    </div>
  );
}

function DeadlineCardView({ card, entry, busy, onPress }: {
  card: DeadlineCard;
  entry: Entry;
  busy: boolean;
  onPress: (l: string, d: string) => void;
}) {
  return (
    <section className="proposal" aria-label="Đề xuất deadline">
      <div className="proposal-head">
        <span className="muted">{card.existing_id ? 'Sửa deadline' : 'Deadline mới'}</span>
        {!entry.used && <span className="chip-hot">Chờ bạn xác nhận</span>}
      </div>
      <h3 className="proposal-title">{card.title}</h3>
      <dl className="proposal-grid">
        <div><dt>Hạn</dt><dd>{card.due_text}</dd></div>
        <div><dt>Còn</dt><dd>{card.left}</dd></div>
        <div><dt>Cần làm</dt><dd>{card.effort_text ? `khoảng ${card.effort_text}` : 'không cần xếp giờ'}</dd></div>
        <div><dt>Nhắc trước</dt><dd>{card.offsets.join(', ')}</dd></div>
      </dl>
      {card.notes && <p className="soft proposal-note">{card.notes}</p>}
      {card.assumption && <p className="soft proposal-note">Cách mình hiểu: {card.assumption}</p>}
      {card.past && <p className="warn proposal-note">Thời điểm này đã qua rồi, bạn kiểm tra lại giúp mình.</p>}
      <Buttons entry={entry} busy={busy} onPress={onPress} />
    </section>
  );
}

function MemoryChip({ card, entry, busy, onPress }: {
  card: MemoryCard;
  entry: Entry;
  busy: boolean;
  onPress: (l: string, d: string) => void;
}) {
  const forget = entry.msg.buttons.find((b) => b.label === 'Quên đi');
  return (
    <div className="memory-chip">
      <Icon name="bookmark" size={14} color="var(--text-3)" />
      <span>Đã nhớ: {card.text}</span>
      {card.kind === 'code' && <span className="chip">code</span>}
      {forget && !entry.used && (
        <button type="button" className="memory-forget" disabled={busy} onClick={() => onPress(forget.label, forget.data)}>
          Quên đi
        </button>
      )}
      {entry.used && <span className="faint">· đã quên</span>}
    </div>
  );
}

export function byline(by: string): string {
  const m = modelFrom(by);
  return m ? `Souler · ${m}` : 'Souler';
}
