import { Select } from '@base-ui/react/select';
import { Switch } from '@base-ui/react/switch';
import { useEffect, useState, type ReactNode } from 'react';
import { api, type Settings, type SettingsValues } from '../api';
import { Icon } from '../components/Icon';
import { TimeInput } from '../components/TimeInput';
import { useDataChanged, useDataVersion } from '../replies';
import { isOffset, offsetLabel, offsetMinutes, useLoad } from '../util';
import { PageState } from './PageState';

const WEEKDAY_ITEMS: Record<string, string> = {
  '0': 'Thứ Hai', '1': 'Thứ Ba', '2': 'Thứ Tư', '3': 'Thứ Năm', '4': 'Thứ Sáu', '5': 'Thứ Bảy', '6': 'Chủ Nhật',
};
const TASK_MODELS: Record<string, string> = { opus: 'Opus (mới nhất)', sonnet: 'Sonnet (mới nhất)' };
const CHAT_MODELS: Record<string, string> = { sonnet: 'Sonnet (mới nhất)', haiku: 'Haiku (nhẹ nhất)', opus: 'Opus (mạnh nhất)' };

export function SettingsPage() {
  const version = useDataVersion();
  const changed = useDataChanged();
  const s = useLoad(() => api.get<Settings>('/api/settings'), [version]);
  const [draft, setDraft] = useState<SettingsValues | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [autostart, setAutostart] = useState<boolean | null>(null);
  const [hotkey, setHotkey] = useState('Ctrl + Alt + S');
  const [newOffset, setNewOffset] = useState('');

  useEffect(() => {
    if (s.data) setDraft(s.data.values);
  }, [s.data]);
  useEffect(() => {
    void window.souler?.getAutostart().then(setAutostart);
    void window.souler?.info().then((i) => setHotkey(i.hotkey));
  }, []);

  if (!s.data || !draft) return <PageState loaded={s} />;
  const base = s.data.values;
  const d = draft;
  const set = <K extends keyof SettingsValues>(k: K, v: SettingsValues[K]) => { setDraft({ ...d, [k]: v }); setMsg(''); };
  const changedKeys = (Object.keys(d) as (keyof SettingsValues)[]).filter((k) => JSON.stringify(d[k]) !== JSON.stringify(base[k]));
  const quietOff = d.quiet_hours === 'off';
  const [qs, qe] = quietOff ? ['23:00', '07:00'] : d.quiet_hours.split('-');

  async function save() {
    setSaving(true);
    setErr('');
    setMsg('');
    try {
      const values = Object.fromEntries(changedKeys.map((k) => [k, d[k]]));
      const r = await api.put<Settings>('/api/settings', { values });
      setDraft(r.values);
      setMsg('Đã lưu. Souler áp dụng ngay.');
      changed();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function flipAutostart(on: boolean) {
    const v = await window.souler?.setAutostart(on);
    setAutostart(v ?? on);
  }

  function addOffset() {
    const o = newOffset.trim().toLowerCase().replace(/\s+/g, '');
    if (isOffset(o) && !d.reminder_offsets.includes(o) && d.reminder_offsets.length < 5) {
      set('reminder_offsets', [...d.reminder_offsets, o].sort((a, b) => offsetMinutes(b) - offsetMinutes(a)));
    }
    setNewOffset('');
  }

  return (
    <div className="page-inner settings">
      <header className="page-head">
        <div className="head-text">
          <h1 className="page-title">Cài đặt</h1>
          <p className="muted head-sub">Thay đổi được ghi vào <span className="mono soft">config.toml</span>, Souler tự áp dụng.</p>
        </div>
        <div className="head-actions">
          {msg && <span className="soft small">{msg}</span>}
          <button className="btn" disabled={!changedKeys.length || saving} onClick={() => { setDraft(base); setErr(''); }}>Huỷ thay đổi</button>
          <button className="btn primary" disabled={!changedKeys.length || saving} onClick={save}>
            {saving ? 'Đang lưu…' : 'Lưu'}
          </button>
        </div>
      </header>
      {err && <div className="banner warn" role="alert">{err}</div>}

      <div className="settings-cols">
        <div className="settings-col">
          <Section title="Nhắc nhở và bản tin">
            <Row label="Nhắc deadline trước" help="Tối đa 5 mốc">
              <div className="offs">
                {d.reminder_offsets.map((o) => (
                  <span key={o} className="off-chip on static">
                    {offsetLabel(o)}
                    <button type="button" className="off-x" aria-label={`Bỏ mốc ${offsetLabel(o)}`}
                      disabled={d.reminder_offsets.length <= 1}
                      onClick={() => set('reminder_offsets', d.reminder_offsets.filter((x) => x !== o))}>
                      <Icon name="close" size={11} />
                    </button>
                  </span>
                ))}
                {d.reminder_offsets.length < 5 && (
                  <>
                    <label className="sr-only" htmlFor="s-off">Thêm mốc</label>
                    <input id="s-off" className="input sm off-input" placeholder="+ 3h" value={newOffset}
                      onChange={(e) => setNewOffset(e.target.value)}
                      onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addOffset(); } }}
                      onBlur={addOffset} />
                  </>
                )}
              </div>
            </Row>
            <Row label="Giờ yên tĩnh" help="Nhắc rơi vào đây được dời sớm hơn">
              <div className="inline">
                <label className="sr-only" htmlFor="q1">Bắt đầu</label>
                <TimeInput id="q1" disabled={quietOff} value={qs} onChange={(v) => set('quiet_hours', `${v}-${qe}`)} />
                <span className="faint">–</span>
                <label className="sr-only" htmlFor="q2">Kết thúc</label>
                <TimeInput id="q2" disabled={quietOff} value={qe} onChange={(v) => set('quiet_hours', `${qs}-${v}`)} />
                <Toggle label="Bật giờ yên tĩnh" checked={!quietOff}
                  onChange={(on) => set('quiet_hours', on ? (base.quiet_hours !== 'off' ? base.quiet_hours : '23:00-07:00') : 'off')} />
              </div>
            </Row>
            <TimeRow id="q3" label="Dời nhắc trong giờ yên tĩnh về" value={d.quiet_shift_to} onChange={(v) => set('quiet_shift_to', v)} />
            <TimeRow id="q4" label="Bản tin sáng (24 giờ tới)" value={d.brief_time} onChange={(v) => set('brief_time', v)} />
          </Section>

          <Section title="Thông minh">
            <Row label="Báo cáo tuần" help="Số liệu và nhận xét của Claude">
              <div className="inline">
                <Pick label="Ngày gửi báo cáo tuần" items={WEEKDAY_ITEMS} value={String(d.weekly_report_weekday)}
                  onChange={(v) => set('weekly_report_weekday', Number(v))} />
                <label className="sr-only" htmlFor="w2">Giờ gửi báo cáo tuần</label>
                <TimeInput id="w2" value={d.weekly_report_time} onChange={(v) => set('weekly_report_time', v)} />
              </div>
            </Row>
            <Row label="Gợi ý chủ động" help="Tối đa 2 lần mỗi ngày, 08:00–20:30">
              <Toggle label="Gợi ý chủ động" checked={d.suggestions} onChange={(v) => set('suggestions', v)} />
            </Row>
          </Section>
        </div>

        <div className="settings-col">
          <Section title="Thời gian biểu">
            <TimeRow id="t1" label="Gửi lịch ngày mai để duyệt lúc" value={d.plan_time} onChange={(v) => set('plan_time', v)} />
            <NumRow id="t2" label="Nhắc trước mỗi khung (phút)" value={d.block_remind_minutes} onChange={(v) => set('block_remind_minutes', v)} />
            <NumRow id="t3" label="Mỗi khung dài tối đa (phút)" value={d.block_max_minutes} onChange={(v) => set('block_max_minutes', v)} />
            <NumRow id="t4" label="Nghỉ giữa hai khung (phút)" value={d.break_minutes} onChange={(v) => set('break_minutes', v)} />
            <NumRow id="t5" label="Tối đa mỗi ngày (giờ)" value={d.daily_max_minutes / 60} step={0.5}
              onChange={(v) => set('daily_max_minutes', Math.round(v * 60))} />
            <NumRow id="t6" label="Chừa đi lại quanh giờ học (phút)" value={d.travel_minutes} onChange={(v) => set('travel_minutes', v)} />
            <NumRow id="t7" label="Việc từ từ mỗi ngày (phút)" value={d.todo_daily_minutes} onChange={(v) => set('todo_daily_minutes', v)} />
          </Section>

          <Section title="Bộ não">
            <Row label="Model cho task code">
              <Pick label="Model cho task code" items={TASK_MODELS} value={d.model} onChange={(v) => set('model', v)} />
            </Row>
            <Row label="Model cho hỏi đáp, deadline">
              <Pick label="Model cho hỏi đáp, deadline" items={CHAT_MODELS} value={d.chat_model} onChange={(v) => set('chat_model', v)} />
            </Row>
          </Section>
        </div>

        <div className="settings-col">
          <Section title="Ứng dụng">
            <Row label="Phím tắt mở Souler" help="Dùng được ở mọi cửa sổ">
              <span className="kbds" aria-label={hotkey}>
                {hotkey.split(' + ').map((k) => <kbd key={k} className="kbd" aria-hidden="true">{k}</kbd>)}
              </span>
            </Row>
            <Row label="Mở cùng Windows" help="Chạy ngầm ở khay, không bật cửa sổ">
              {autostart === null ? <span className="faint small">…</span> :
                <Toggle label="Mở cùng Windows" checked={autostart} onChange={flipAutostart} />}
            </Row>
            <Row label="Bấm nút đóng (X)" help="Thoát hẳn: chuột phải biểu tượng ở khay, chọn Thoát hẳn">
              <span className="soft small">Thu xuống khay</span>
            </Row>
          </Section>

          <Section title="Hệ thống">
            <Row label="Tài khoản chạy task"
              help={s.data.info.task_account ? `${s.data.info.task_account} · Windows khoá souler-data` : 'Đang chạy dưới tài khoản của bạn'}>
              <span className={`status-dot${s.data.info.task_account ? '' : ' off'}`}>{s.data.info.task_account ? 'Đang bật' : 'Tắt'}</span>
            </Row>
            <Row label="Telegram" help="Chỉ nghe tài khoản của bạn">
              <span className={`status-dot${s.data.info.telegram ? '' : ' off'}`}>{s.data.info.telegram ? 'Đã kết nối' : 'Chưa kết nối'}</span>
            </Row>
            <Row label="Cổng nội bộ" help="127.0.0.1 · cần mã bí mật · tài khoản task không gọi được">
              <span className="status-dot">Đang mở</span>
            </Row>
            <Row label="Giữ máy thức khi cắm sạc" help="Màn hình vẫn tắt, Souler vẫn nhận task">
              <Toggle label="Giữ máy thức khi cắm sạc" checked={d.keep_awake_on_ac} onChange={(v) => set('keep_awake_on_ac', v)} />
            </Row>
          </Section>
        </div>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = `s-${title.replace(/\s+/g, '-')}`;
  return (
    <section aria-labelledby={id} className="surface set-section">
      <h2 id={id} className="surface-label set-title">{title}</h2>
      {children}
    </section>
  );
}

function Row({ label, help, children, htmlFor }: { label: string; help?: string; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="set-row">
      <div className="set-label">
        {htmlFor ? <label htmlFor={htmlFor} className="set-name">{label}</label> : <span className="set-name">{label}</span>}
        {help && <span className="muted small">{help}</span>}
      </div>
      {children}
    </div>
  );
}

function TimeRow({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: string) => void }) {
  return (
    <Row label={label} htmlFor={id}>
      <TimeInput id={id} value={value} onChange={onChange} />
    </Row>
  );
}

function NumRow({ id, label, value, onChange, step = 1 }: {
  id: string; label: string; value: number; onChange: (v: number) => void; step?: number;
}) {
  return (
    <Row label={label} htmlFor={id}>
      <input id={id} type="number" className="input sm mono w-num" step={step} min={0} value={value}
        onChange={(e) => onChange(Number(e.target.value))} />
    </Row>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <Switch.Root className="switch" checked={checked} onCheckedChange={(v) => onChange(v)} aria-label={label}>
      <Switch.Thumb className="switch-thumb" />
    </Switch.Root>
  );
}

function Pick({ label, items, value, onChange }: {
  label: string; items: Record<string, string>; value: string; onChange: (v: string) => void;
}) {
  return (
    <Select.Root items={items} value={value} onValueChange={(v) => { if (v != null) onChange(String(v)); }}>
      <Select.Trigger className="select" aria-label={label}>
        <Select.Value />
        <Select.Icon className="select-icon"><Icon name="down" size={14} /></Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Positioner className="select-pos" sideOffset={6}>
          <Select.Popup className="select-popup">
            <Select.List>
              {Object.entries(items).map(([v, l]) => (
                <Select.Item key={v} value={v} className="select-item">
                  <Select.ItemText>{l}</Select.ItemText>
                </Select.Item>
              ))}
            </Select.List>
          </Select.Popup>
        </Select.Positioner>
      </Select.Portal>
    </Select.Root>
  );
}
