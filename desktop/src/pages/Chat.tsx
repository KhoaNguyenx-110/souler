import { Fragment, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { api, type ChatHistory, type ChatTurn, type Messages, type SoulerMessage } from '../api';
import { Icon } from '../components/Icon';
import { byline, SoulerReplies } from '../components/Reply';
import { RichText } from '../components/RichText';
import { useDataChanged, useDataVersion } from '../replies';
import { hhmm, isoDate, useLoad } from '../util';
import { PageState } from './PageState';

type Rich = { key: number; messages: SoulerMessage[] };

function viaText(via: string): string {
  return via === 'app' ? 'trên máy' : 'qua Telegram';
}

function dayText(iso: string, todayIso: string): string {
  const d = isoDate(iso);
  if (d === todayIso) return 'Hôm nay';
  const [y, m, dd] = d.split('-');
  return `${dd}/${m}/${y}`;
}

export function ChatPage() {
  const version = useDataVersion();
  const changed = useDataChanged();
  const hist = useLoad(() => api.get<ChatHistory>('/api/chat'), [version], 5000);
  const [rich, setRich] = useState<Record<number, Rich>>({});
  const [orphans, setOrphans] = useState<(Rich & { text: string })[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const endRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  const turns = hist.data?.turns ?? [];
  const count = turns.length + orphans.length + Object.keys(rich).length + (pending ? 1 : 0);
  useEffect(() => {
    if (stick.current) endRef.current?.scrollIntoView({ block: 'end' });
  }, [count]);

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
    try {
      await api.post('/api/chat/new');
      setRich({});
      setOrphans([]);
      await hist.reload();
    } catch (e) {
      setError((e as Error).message);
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
  const todayIso = new Date().toLocaleDateString('sv-SE');

  // Gắn câu trả lời "giàu" (thẻ, nút) vào đúng lượt hỏi; bỏ bản chữ thường của lượt đó.
  const rows: { turn: ChatTurn; rich?: Rich; hide: boolean }[] = [];
  let skipping = false;
  for (const t of turns) {
    if (t.role === 'owner') {
      skipping = !!rich[t.id];
      rows.push({ turn: t, rich: rich[t.id], hide: false });
    } else {
      rows.push({ turn: t, hide: skipping });
    }
  }

  return (
    <div className="chat-page">
      <div className="chat-inner">
        <header className="page-head chat-head">
          <div className="head-text">
            <h1 className="page-title">Hỏi đáp</h1>
            <p className="muted small head-sub">
              Chung một cuộc trò chuyện với Telegram ·{' '}
              {h.session_active && h.continues_until
                ? <>nối tiếp tới <span className="mono soft">{hhmm(h.continues_until)}</span> nếu không nhắn thêm</>
                : 'tin tiếp theo sẽ mở cuộc trò chuyện mới'}
            </p>
          </div>
          <button className="btn" onClick={newChat} disabled={!!pending}>Cuộc trò chuyện mới</button>
        </header>

        <div className="chat-log" role="log" aria-label="Cuộc trò chuyện" ref={listRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}>
          {rows.length === 0 && !pending && orphans.length === 0 && (
            <p className="empty chat-empty">Chưa có tin nào trong 7 ngày qua. Hỏi gì cũng được, hoặc nhắn deadline, giờ bận, việc từ từ.</p>
          )}
          {rows.map(({ turn, rich: r, hide }, i) => {
            const prev = rows[i - 1]?.turn;
            const newDay = !prev || isoDate(prev.at) !== isoDate(turn.at);
            const newSession = prev && prev.session !== turn.session;
            return (
              <Fragment key={turn.id}>
                {(newDay || newSession) && (
                  <div className="chat-sep" role="separator">
                    <span>{newDay ? dayText(turn.at, todayIso) : 'Cuộc trò chuyện mới'}</span>
                  </div>
                )}
                {!hide && (turn.role === 'owner' ? (
                  <OwnerBubble text={turn.text} meta={`${hhmm(turn.at)} · ${viaText(turn.via)}`} />
                ) : (
                  <SoulerTurn meta={`Souler · ${h.model} · ${hhmm(turn.at)}`}><RichText text={turn.text} /></SoulerTurn>
                ))}
                {r && (
                  <SoulerTurn meta={`${byline(r.messages[0]?.by ?? '')} · ${hhmm(turn.at)}`}>
                    <SoulerReplies key={r.key} messages={r.messages} onChanged={() => { changed(); void hist.reload(); }} />
                  </SoulerTurn>
                )}
              </Fragment>
            );
          })}
          {orphans.map((o) => (
            <Fragment key={o.key}>
              <OwnerBubble text={o.text} meta="trên máy" />
              <SoulerTurn meta={byline(o.messages[0]?.by ?? '')}>
                <SoulerReplies messages={o.messages} onChanged={() => { changed(); void hist.reload(); }} />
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
            placeholder="Hỏi gì cũng được, hoặc nhắn deadline, giờ bận, việc từ từ…" />
          <button type="submit" className="btn primary send" aria-label="Gửi" disabled={!text.trim() || !!pending}>
            <Icon name="send" size={18} stroke={2.2} />
          </button>
        </form>
        <p className="faint small composer-help">
          Enter để gửi · Shift + Enter xuống dòng · Souler tự nhớ điều lâu dài về bạn, bấm Quên đi để xoá
        </p>
      </div>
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
