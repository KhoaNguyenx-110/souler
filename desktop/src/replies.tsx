import { AnimatePresence, motion } from 'motion/react';
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import type { SoulerMessage } from './api';
import { Icon } from './components/Icon';
import { SoulerReplies } from './components/Reply';

type ShowReply = (messages: SoulerMessage[], title?: string) => void;
type Ctx = { show: ShowReply; changed: () => void; version: number };

const ReplyCtx = createContext<Ctx>({ show: () => {}, changed: () => {}, version: 0 });

/** Hiện câu trả lời của Souler ở góc phải (dùng ở các trang không phải Hỏi đáp). */
export function useShowReply(): ShowReply {
  return useContext(ReplyCtx).show;
}

/** Số tăng mỗi khi dữ liệu có thể đã đổi (bấm Lưu, Đã làm...): các trang đưa vào deps để tải lại. */
export function useDataVersion(): number {
  return useContext(ReplyCtx).version;
}

export function useDataChanged(): () => void {
  return useContext(ReplyCtx).changed;
}

export function ReplyHost({ children }: { children: ReactNode }) {
  const [group, setGroup] = useState<{ id: number; title: string; messages: SoulerMessage[] } | null>(null);
  const [version, setVersion] = useState(0);

  const show = useCallback<ShowReply>((messages, title = 'Souler') => {
    if (!messages.length) return;
    setGroup({ id: Date.now(), title, messages });
  }, []);
  const changed = useCallback(() => setVersion((v) => v + 1), []);
  const value = useMemo(() => ({ show, changed, version }), [show, changed, version]);

  return (
    <ReplyCtx.Provider value={value}>
      {children}
      <AnimatePresence>
        {group && (
          <motion.aside
            key={group.id}
            className="reply-panel"
            aria-label="Souler trả lời"
            role="status"
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 8 }}
            transition={{ duration: 0.2, ease: [0.2, 0, 0, 1] }}
          >
            <div className="reply-panel-head">
              <span className="muted">{group.title}</span>
              <button type="button" className="btn icon" aria-label="Đóng" onClick={() => setGroup(null)}>
                <Icon name="close" size={14} />
              </button>
            </div>
            <div className="reply-panel-body">
              <SoulerReplies key={group.id} messages={group.messages} onChanged={changed} compact />
            </div>
          </motion.aside>
        )}
      </AnimatePresence>
    </ReplyCtx.Provider>
  );
}
