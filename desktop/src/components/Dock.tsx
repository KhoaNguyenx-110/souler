import { motion, useMotionValue, useReducedMotion, useSpring, useTransform, type MotionValue } from 'motion/react';
import { useRef, useState } from 'react';
import type { Status } from '../api';
import { Icon, StatusGlyph, type IconName } from './Icon';

export type PageKey = 'today' | 'week' | 'deadline' | 'chat' | 'commands' | 'settings';

const NAV: { key: PageKey; label: string; icon: IconName }[] = [
  { key: 'today', label: 'Hôm nay', icon: 'today' },
  { key: 'week', label: 'Lịch tuần', icon: 'week' },
  { key: 'deadline', label: 'Deadline', icon: 'deadline' },
  { key: 'chat', label: 'Hỏi đáp', icon: 'chat' },
  { key: 'commands', label: 'Lệnh', icon: 'commands' },
  { key: 'settings', label: 'Cài đặt', icon: 'settings' },
];

const BASE = 44;
const PEAK = 62;
const REACH = 150; // px: chuột trong khoảng này thì icon to dần
// Lò xo tắt dần nhanh, không nảy (luật chuyển động: không nảy lò xo khắp nơi).
const SPRING = { stiffness: 420, damping: 40, mass: 0.5 };

export function Dock({ active, onPick, status, offline, badge, onRefresh, refreshing }: {
  active: PageKey;
  onPick: (k: PageKey) => void;
  status: Status | null;
  offline: boolean;
  badge: number;
  onRefresh: () => void;
  refreshing: boolean;
}) {
  const mouseX = useMotionValue(Infinity);
  return (
    <nav aria-label="Điều hướng chính" className="dock" onMouseMove={(e) => mouseX.set(e.clientX)}
      onMouseLeave={() => mouseX.set(Infinity)}>
      {NAV.map((n) => (
        <DockItem key={n.key} mouseX={mouseX} label={n.label} active={n.key === active}
          badge={n.key === 'deadline' && badge > 0 ? badge : 0} onClick={() => onPick(n.key)}>
          <Icon name={n.icon} size={20} stroke={1.8} color={n.key === active ? '#FFFFFF' : 'var(--text-2)'} />
        </DockItem>
      ))}
      <span className="dock-sep" aria-hidden="true" />
      <DockItem mouseX={mouseX} label={offline ? 'Souler chưa chạy' : 'Souler đang chạy · bấm để cập nhật hạn mức'}
        active={false} badge={0} onClick={offline || refreshing ? undefined : onRefresh}
        tip={<StatusTip status={status} offline={offline} refreshing={refreshing} />}>
        <StatusGlyph size={20} color={offline ? 'var(--text-4)' : 'var(--teal)'} />
      </DockItem>
    </nav>
  );
}

function DockItem({ mouseX, label, active, badge, onClick, tip, children }: {
  mouseX: MotionValue<number>;
  label: string;
  active: boolean;
  badge: number;
  onClick?: () => void;
  tip?: React.ReactNode;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const reduce = useReducedMotion();
  const [hover, setHover] = useState(false);
  const distance = useTransform(mouseX, (x) => {
    const b = ref.current?.getBoundingClientRect();
    return b ? x - (b.left + b.width / 2) : Infinity;
  });
  const size = useSpring(useTransform(distance, [-REACH, 0, REACH], [BASE, PEAK, BASE]), SPRING);
  const lift = useSpring(useTransform(distance, [-REACH, 0, REACH], [0, -10, 0]), SPRING);
  const y = useTransform(lift, (v) => v + (active ? -5 : 0));

  return (
    <div className="dock-slot">
      {hover && (tip ?<div role="tooltip" className="dock-tip wide">{tip}</div> :
        <span role="tooltip" className="dock-tip">{label}</span>)}
      <motion.button
        ref={ref}
        type="button"
        className={`dock-item${active ? ' active' : ''}${onClick ? '' : ' passive'}`}
        aria-label={label}
        aria-current={active ? 'page' : undefined}
        onClick={onClick}
        onMouseEnter={() => setHover(true)}
        onMouseLeave={() => setHover(false)}
        onFocus={() => setHover(true)}
        onBlur={() => setHover(false)}
        style={reduce ? { width: BASE, height: BASE, y: active ? -5 : 0 } : { width: size, height: size, y }}
      >
        {children}
        {badge > 0 && <span className="dock-badge mono">{badge}</span>}
      </motion.button>
      <span className="dock-dot" aria-hidden="true" style={{ background: active ? 'var(--teal)' : 'transparent' }} />
    </div>
  );
}

const STALE_S = 30 * 60;

function clockOf(epochS: number): string {
  const d = new Date(epochS * 1000);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function StatusTip({ status, offline, refreshing }: { status: Status | null; offline: boolean; refreshing: boolean }) {
  const stale = !!status?.rate_at && Date.now() / 1000 - status.rate_at > STALE_S;
  if (offline || !status) {
    return (
      <>
        <span className="tip-title"><span className="tip-dot off" />Souler chưa chạy</span>
        <span>App chưa kết nối được Souler. Bật Souler bằng bat-souler.cmd hoặc khởi động lại máy.</span>
      </>
    );
  }
  return (
    <>
      <span className="tip-title"><span className="tip-dot" />Souler đang chạy</span>
      {status.current_task ? (
        <span className="tip-row">Đang làm task<b className="mono">#{status.current_task.id}</b></span>
      ) : (
        <span className="tip-row">Task<b>không có task chạy</b></span>
      )}
      {status.task_account && <span className="tip-row">Task chạy dưới<b className="mono">{status.task_account}</b></span>}
      <span className="tip-row">Hạn mức 5 giờ<b className={`mono${stale ? ' stale' : ''}`}>{status.rate_five_hour_pct != null ? `${status.rate_five_hour_pct}%` : 'chưa có số liệu'}</b></span>
      {status.rate_at != null && (
        <span className={`tip-sub${stale ? ' stale' : ''}`}>
          lấy lúc {clockOf(status.rate_at)}{stale ? ' (đã cũ)' : ''}
          {status.rate_five_hour_resets_at ? ` · khung làm mới lúc ${clockOf(status.rate_five_hour_resets_at)}` : ''}
        </span>
      )}
      <span className="tip-row">Telegram<b>{status.telegram ? 'đã kết nối' : 'chưa kết nối'}</b></span>
      <span className="tip-hint">{refreshing || status.rate_refreshing ? 'Đang lấy hạn mức mới…' : 'Bấm để cập nhật hạn mức (một câu Haiku siêu nhỏ)'}</span>
    </>
  );
}
