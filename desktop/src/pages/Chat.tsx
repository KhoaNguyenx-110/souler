import { AlertDialog } from '@base-ui/react/alert-dialog';
import { Fragment, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  api, type ChatHistory, type ChatTurn, type ConversationHead, type Messages, type PastConversation, type SoulerMessage,
} from '../api';
import { Icon } from '../components/Icon';
import { byline, SoulerReplies } from '../components/Reply';
import { RichText } from '../components/RichText';
import { useDataChanged, useDataVersion } from '../replies';
import { hhmm, isoDate, remember, useLoad } from '../util';
import { CHAT_DRAFT_KEY } from './Commands';
import { PageState } from './PageState';

type Rich = { key: number; messages: SoulerMessage[] };

function viaText(via: string): string {
  return via === 'app' ? 'trên máy' : 'qua Telegram';
}

/** "2026-12-20T22:19+07:00" -> "20/12". */
function ddmm(iso: string | null): string {
  if (!iso) return '';
  const [, m, d] = isoDate(iso).split('-');
  return `${d}/${m}`;
}

function fmtBytes(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1).replace('.', ',')} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} byte`;
}

function dayText(iso: string, todayIso: string): string {
  return isoDate(iso) === todayIso ? 'Hôm nay' : ddmm(iso);
}

/** Chữ trang Lệnh điền sẵn (bấm "Dùng"): lấy một lần rồi xoá. */
function takeDraft(): string {
  const v = remember(CHAT_DRAFT_KEY) ?? '';
  if (v) remember(CHAT_DRAFT_KEY, '');
  return v;
}

export function ChatPage() {
  const version = useDataVersion();
  const changed = useDataChanged();
  const hist = useLoad(() => api.get<ChatHistory>('/api/chat'), [version], 5000);
  const [view, setView] = useState<number | null>(null); // null = cuộc đang mở
  const past = useLoad(
    () => (view === null ? Promise.resolve(null) : api.get<PastConversation>(`/api/chats/${view}`)), [view, version]);
  const [rich, setRich] = useState<Record<number, Rich>>({});
  const [orphans, setOrphans] = useState<(Rich & { text: string })[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [text, setText] = useState(takeDraft);
  const hadDraft = useRef(text !== '');
  const [error, setError] = useState('');
  const [confirmNew, setConfirmNew] = useState(false);
  const [del, setDel] = useState<{ id: number | null; title: string } | null>(null); // id null = tất cả cuộc cũ
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState('');
  const endRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  const turns = hist.data?.turns ?? [];
  const count = turns.length + orphans.length + Object.keys(rich).length + (pending ? 1 : 0);
  useEffect(() => {
    if (stick.current && view === null) endRef.current?.scrollIntoView({ block: 'end' });
  }, [count, view]);

  async function send(ev?: FormEvent) {
    ev?.preventDefault();
    const t = text.trim();
    if (!t || pending) return;
    const before = Math.max(0, ...turns.map((x) => x.id));
    setPending(t);
    setText('');
    setError('');
    stick.current = true;
    try {
      const r = await api.post<Messages>('/api/chat', { text: t });
      const h = await api.get<ChatHistory>('/api/chat');
      const mine = [...h.turns].reverse().find((x) => x.role === 'owner' && x.id > before && x.text === t);
      const entry = { key: Date.now(), messages: r.messages };
      if (mine) setRich((m) => ({ ...m, [mine.id]: entry }));
      else if (r.messages.length) setOrphans((o) => [...o, { ...entry, text: t }]);
      await hist.reload();
      changed();
    } catch (e) {
      setError((e as Error).message);
      setText(t);
    } finally {
      setPending(null);
    }
  }

  async function newChat() {
    setConfirmNew(false);
    try {
      await api.post('/api/chat/new');
      setRich({});
      setOrphans([]);
      setView(null);
      await hist.reload();
      changed();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function doDelete() {
    if (!del) return;
    setDeleting(true);
    try {
      const r = await api.del<{ deleted: number; freed_bytes: number }>(del.id === null ? '/api/chats' : `/api/chats/${del.id}`);
      setNotice(`Đã xoá ${r.deleted} cuộc · giải phóng ${fmtBytes(r.freed_bytes)}`);
      if (del.id === null || del.id === view) setView(null);
      setDel(null);
      await hist.reload();
    } catch (e) {
      setNotice((e as Error).message);
      setDel(null);
    } finally {
      setDeleting(false);
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  }

  if (!hist.data) return <div className="chat-page"><PageState loaded={hist} /></div>;
  const h = hist.data;
  const cur = h.conversation;
  const todayIso = new Date().toLocaleDateString('sv-SE');
  const onChanged = () => { changed(); void hist.reload(); };

  return (
    <div className="chat-page">
      <div className="chat-layout">
        <aside className="conv-list" aria-label="Các cuộc trò chuyện">
          <h2 className="label">Cuộc trò chuyện</h2>
          <button type="button" className={`conv-item${view === null ? ' sel' : ''}`} aria-current={view === null || undefined}
            onClick={() => setView(null)}>
            <span className="conv-title"><span className="live-dot" aria-hidden="true" />Đang mở</span>
            <span className="faint small">
              {cur && cur.turns > 0 ? `${cur.turns} lượt · từ ${hhmm(cur.started_at ?? '')} ${ddmm(cur.started_at)}` : 'Chưa có tin nào'}
            </span>
          </button>
          {h.past.length > 0 && <h3 className="label conv-sub">Đã kết thúc · giữ 30 ngày</h3>}
          <div className="conv-past">
            {h.past.map((c) => (
              <div key={c.id} className={`conv-row${view === c.id ? ' sel' : ''}`}>
                <button type="button" className={`conv-item${view === c.id ? ' sel' : ''}`}
                  aria-current={view === c.id || undefined} onClick={() => setView(c.id)}>
                  <span className="conv-title">{c.title}</span>
                  <span className="faint small">
                    {ddmm(c.ended_at)} · {c.turns} lượt{c.summarizing ? ' · đang tóm tắt' : ''}
                  </span>
                </button>
                <button type="button" className="btn icon conv-del" aria-label={`Xoá cuộc: ${c.title}`}
                  onClick={() => setDel({ id: c.id, title: c.title })}>
                  <Icon name="trash" size={15} />
                </button>
              </div>
            ))}
          </div>
          {h.past.length > 0 && (
            <button type="button" className="btn ghost sm conv-del-all"
              onClick={() => setDel({ id: null, title: `${h.past.length} cuộc đã kết thúc` })}>
              Xoá tất cả cuộc cũ
            </button>
          )}
          {notice && <p className="soft small conv-notice" role="status">{notice}</p>}
          <AlertDialog.Root open={!!del} onOpenChange={(o) => { if (!o) setDel(null); }}>
            <AlertDialog.Portal>
              <AlertDialog.Backdrop className="dialog-backdrop" />
              <AlertDialog.Popup className="dialog">
                <AlertDialog.Title className="dialog-title">
                  {del?.id === null ? `Xoá tất cả ${del.title}?` : `Xoá "${del?.title}"?`}
                </AlertDialog.Title>
                <AlertDialog.Description className="dialog-desc">
                  Xoá hết dấu vết: toàn văn, tên và tóm tắt (Souler không còn nhớ cuộc này), file phiên của Claude Code
                  trên ổ C và nhật ký hỏi đáp. Không hoàn tác được. Điều Souler đã nhớ về bạn (/nho) vẫn giữ.
                </AlertDialog.Description>
                <div className="dialog-actions">
                  <AlertDialog.Close className="btn in">Giữ lại</AlertDialog.Close>
                  <button type="button" className="btn primary" disabled={deleting} onClick={doDelete}>
                    {deleting ? 'Đang xoá…' : 'Xoá'}
                  </button>
                </div>
              </AlertDialog.Popup>
            </AlertDialog.Portal>
          </AlertDialog.Root>
        </aside>

        {view !== null ? (
          <PastView loaded={past.data} error={past.error} todayIso={todayIso} onBack={() => setView(null)}
            onDelete={(id, title) => setDel({ id, title })} />
        ) : (
          <div className="chat-inner">
            <header className="page-head chat-head">
              <div className="head-text">
                <h1 className="page-title">Hỏi đáp</h1>
                <p className="muted small head-sub">
                  Chung với Telegram ·{' '}
                  {cur && cur.turns > 0
                    ? <>cuộc này bắt đầu <span className="mono soft">{hhmm(cur.started_at ?? '')}</span> {ddmm(cur.started_at)}, {cur.turns} lượt</>
                    : 'tin tiếp theo mở đầu một cuộc mới'}
                </p>
              </div>
              <AlertDialog.Root open={confirmNew} onOpenChange={setConfirmNew}>
                <AlertDialog.Trigger className="btn" disabled={!cur || cur.turns === 0 || !!pending}>
                  Cuộc trò chuyện mới
                </AlertDialog.Trigger>
                <AlertDialog.Portal>
                  <AlertDialog.Backdrop className="dialog-backdrop" />
                  <AlertDialog.Popup className="dialog">
                    <AlertDialog.Title className="dialog-title">Kết thúc cuộc này, mở cuộc mới?</AlertDialog.Title>
                    <AlertDialog.Description className="dialog-desc">
                      Cuộc hiện tại được tóm tắt và đặt tên, xem lại được trong 30 ngày nhưng không nói tiếp được. Souler
                      vẫn nhớ ý chính qua bản tóm tắt. Telegram cũng chuyển sang cuộc mới và nhận một dòng báo.
                    </AlertDialog.Description>
                    <div className="dialog-actions">
                      <AlertDialog.Close className="btn in">Ở lại</AlertDialog.Close>
                      <button type="button" className="btn primary" onClick={newChat}>Mở cuộc mới</button>
                    </div>
                  </AlertDialog.Popup>
                </AlertDialog.Portal>
              </AlertDialog.Root>
            </header>

            <div className="chat-log" role="log" aria-label="Cuộc trò chuyện đang mở"
              onScroll={(e) => {
                const el = e.currentTarget;
                stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
              }}>
              {turns.length === 0 && !pending && orphans.length === 0 && (
                <p className="empty chat-empty">
                  Cuộc trò chuyện mới. Hỏi gì cũng được, hoặc nhắn deadline, giờ bận, việc từ từ. Nhắn trên Telegram cũng
                  vào cuộc này.
                </p>
              )}
              <TurnList turns={turns} rich={rich} model={h.model} todayIso={todayIso} onChanged={onChanged} />
              {orphans.map((o) => (
                <Fragment key={o.key}>
                  <OwnerBubble text={o.text} meta="trên máy" />
                  <SoulerTurn meta={byline(o.messages[0]?.by ?? '')}>
                    <SoulerReplies messages={o.messages} onChanged={onChanged} />
                  </SoulerTurn>
                </Fragment>
              ))}
              {pending && (
                <>
                  <OwnerBubble text={pending} meta="đang gửi · trên máy" />
                  <div className="typing" aria-live="polite">Souler đang trả lời…</div>
                </>
              )}
              <div ref={endRef} />
            </div>

            {h.waiting && <p className="chat-waiting">{h.waiting}</p>}
            {error && <p className="warn small">{error}</p>}
            <form className="composer" onSubmit={send}>
              <label htmlFor="msg" className="sr-only">Tin nhắn cho Souler</label>
              <textarea id="msg" rows={2} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
                autoFocus={hadDraft.current} onFocus={(e) => { const n = e.target.value.length; e.target.setSelectionRange(n, n); }}
                placeholder="Hỏi gì cũng được, hoặc nhắn deadline, giờ bận, việc từ từ…" />
              <button type="submit" className="btn primary send" aria-label="Gửi" disabled={!text.trim() || !!pending}>
                <Icon name="send" size={18} stroke={2.2} />
              </button>
            </form>
            <p className="faint small composer-help">
              Enter để gửi · Shift + Enter xuống dòng · trên Telegram gõ /moi để mở cuộc mới
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function TurnList({ turns, rich, model, todayIso, onChanged }: {
  turns: ChatTurn[];
  rich: Record<number, Rich>;
  model: string;
  todayIso: string;
  onChanged?: () => void;
}) {
  // Câu trả lời "giàu" (thẻ, nút) gắn vào đúng lượt hỏi; bản chữ thường của lượt đó thì ẩn.
  let skipping = false;
  return (
    <>
      {turns.map((t, i) => {
        if (t.role === 'owner') skipping = !!rich[t.id];
        const hide = t.role === 'souler' && skipping;
        const prev = turns[i - 1];
        const newDay = !prev || isoDate(prev.at) !== isoDate(t.at);
        const r = t.role === 'owner' ? rich[t.id] : undefined;
        return (
          <Fragment key={t.id}>
            {newDay && <div className="chat-sep" role="separator"><span>{dayText(t.at, todayIso)}</span></div>}
            {!hide && (t.role === 'owner' ? (
              <OwnerBubble text={t.text} meta={`${hhmm(t.at)} · ${viaText(t.via)}`} />
            ) : (
              <SoulerTurn meta={`Souler · ${model} · ${hhmm(t.at)}`}><RichText text={t.text} /></SoulerTurn>
            ))}
            {r && (
              <SoulerTurn meta={`${byline(r.messages[0]?.by ?? '')} · ${hhmm(t.at)}`}>
                <SoulerReplies key={r.key} messages={r.messages} onChanged={onChanged} />
              </SoulerTurn>
            )}
          </Fragment>
        );
      })}
    </>
  );
}

function PastView({ loaded, error, todayIso, onBack, onDelete }: {
  loaded: PastConversation | null;
  error: string;
  todayIso: string;
  onBack: () => void;
  onDelete: (id: number, title: string) => void;
}) {
  const c: ConversationHead | undefined = loaded?.conversation;
  return (
    <div className="chat-inner">
      <header className="page-head chat-head">
        <div className="head-text">
          <h1 className="page-title past-title">{c ? c.title : 'Cuộc trò chuyện cũ'}</h1>
          <p className="muted small head-sub">
            {c ? `Đã kết thúc ${ddmm(c.ended_at)} · ${c.turns} lượt · chỉ xem lại` : error || 'Đang tải…'}
          </p>
        </div>
        <div className="head-actions">
          {c && <button type="button" className="btn danger" onClick={() => onDelete(c.id, c.title)}>Xoá cuộc này</button>}
          <button type="button" className="btn" onClick={onBack}>Về cuộc đang mở</button>
        </div>
      </header>
      {c && (
        <section className="past-summary" aria-label="Tóm tắt">
          <span className="label">Tóm tắt</span>
          <p className="soft">{c.summary || 'Souler đang tóm tắt cuộc này, xem lại sau ít phút.'}</p>
        </section>
      )}
      <div className="chat-log" role="log" aria-label="Cuộc trò chuyện đã kết thúc">
        {loaded && <TurnList turns={loaded.turns} rich={{}} model={loaded.model} todayIso={todayIso} />}
      </div>
      <p className="faint small composer-help">
        Cuộc này đã kết thúc. Muốn hỏi tiếp thì nhắn ở cuộc đang mở: Souler vẫn nhớ ý chính qua bản tóm tắt.
      </p>
    </div>
  );
}

function OwnerBubble({ text, meta }: { text: string; meta: string }) {
  return (
    <div className="owner-turn">
      <div className="owner-bubble">{text}</div>
      <span className="faint small">{meta}</span>
    </div>
  );
}

function SoulerTurn({ meta, children }: { meta: string; children: React.ReactNode }) {
  return (
    <div className="souler-turn">
      <span className="muted small">{meta}</span>
      {children}
    </div>
  );
}
