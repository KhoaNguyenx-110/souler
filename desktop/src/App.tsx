import { AnimatePresence, MotionConfig, motion } from 'motion/react';
import { useState } from 'react';
import { api, type Status } from './api';
import { Dock, type PageKey } from './components/Dock';
import { ChatPage } from './pages/Chat';
import { CommandsPage } from './pages/Commands';
import { DeadlinesPage } from './pages/Deadlines';
import { SettingsPage } from './pages/Settings';
import { TodayPage } from './pages/Today';
import { WeekPage } from './pages/Week';
import { ReplyHost, useDataVersion, useShowReply } from './replies';
import { remember, useLoad } from './util';

const PAGES: PageKey[] = ['today', 'week', 'deadline', 'chat', 'commands', 'settings'];

function initialPage(): PageKey {
  const p = remember('souler.page') as PageKey | null;
  return p && PAGES.includes(p) ? p : 'today';
}

function Shell() {
  const [page, setPage] = useState<PageKey>(initialPage);
  const version = useDataVersion();
  const status = useLoad(() => api.get<Status>('/api/status'), [version], 30_000);
  const show = useShowReply();
  const [refreshing, setRefreshing] = useState(false);

  async function refreshRate() {
    setRefreshing(true);
    try {
      await api.post('/api/usage');
      await status.reload();
    } catch (e) {
      show([{ text: (e as Error).message, by: '', buttons: [], card: null }]);
    } finally {
      setRefreshing(false);
    }
  }

  function go(p: PageKey) {
    setPage(p);
    remember('souler.page', p);
  }

  const body = {
    today: <TodayPage onNavigate={go} />,
    week: <WeekPage />,
    deadline: <DeadlinesPage />,
    chat: <ChatPage />,
    commands: <CommandsPage onNavigate={go} />,
    settings: <SettingsPage />,
  }[page];

  return (
    <div className="app">
      <div className="titlebar">
        <span className="dot" aria-hidden="true" />
        <span>Souler</span>
      </div>
      <AnimatePresence mode="wait" initial={false}>
        <motion.main
          key={page}
          className={page === 'chat' ? 'pane fixed' : 'pane scroll'}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18, ease: [0.2, 0, 0, 1] }}
        >
          <div className={page === 'chat' ? 'page chat' : 'page'}>{body}</div>
        </motion.main>
      </AnimatePresence>
      <Dock active={page} onPick={go} status={status.data} offline={status.offline || (!!status.error && !status.data)}
        badge={status.data?.deadline_count ?? 0} onRefresh={refreshRate} refreshing={refreshing} />
    </div>
  );
}

export function App() {
  return (
    // Tôn trọng "giảm chuyển động" của Windows (Settings > Accessibility > Visual effects > Animation effects).
    <MotionConfig reducedMotion="user">
      <ReplyHost>
        <Shell />
      </ReplyHost>
    </MotionConfig>
  );
}
