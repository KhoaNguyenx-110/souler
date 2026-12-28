import { Toggle } from '@base-ui/react/toggle';
import { ToggleGroup } from '@base-ui/react/toggle-group';
import { useState } from 'react';
import type { PageKey } from '../components/Dock';
import { Icon } from '../components/Icon';
import { remember } from '../util';

/** Dùng được trong ô Hỏi đáp của app không:
 *  yes = như trên Telegram · part = gõ được nhưng một phần kết quả gửi về Telegram · no = chỉ trên Telegram. */
type Avail = 'yes' | 'part' | 'no';

type Cmd = {
  syntax: string;       // cách gõ (lệnh) hoặc ví dụ câu nhắn tự nhiên
  natural?: boolean;    // không phải lệnh: nhắn tự nhiên / thao tác gửi file
  use: string;          // công dụng
  avail: Avail;
  note?: string;        // ghi chú về Hỏi đáp / Telegram
  fill?: string;        // chữ điền sẵn vào ô Hỏi đáp khi bấm "Dùng"
};

type Group = { title: string; about: string; cmds: Cmd[] };

const GROUPS: Group[] = [
  {
    title: 'Task code từ xa',
    about: 'Souler chạy Claude Code trên máy, tối đa 30 phút mỗi lượt, trên nhánh riêng souler/task-<số>.',
    cmds: [
      { syntax: '/task <dự án> <việc cần làm>', use: 'Giao một task code cho dự án trong D:\\Souler.', avail: 'part',
        note: 'Giao được từ app; tiến độ, xin phép việc rủi ro và báo cáo gửi về Telegram + Gmail.', fill: '/task ' },
      { syntax: '/projects', use: 'Danh sách dự án giao task được.', avail: 'yes', fill: '/projects' },
      { syntax: '/status', use: 'Souler đang làm gì, hàng chờ, hạn mức gói Claude.', avail: 'yes', fill: '/status' },
      { syntax: '/usage', use: 'Lấy % hạn mức mới nhất (khung 5 giờ, 7 ngày).', avail: 'yes',
        note: 'Trên app có thể bấm biểu tượng trạng thái ở cuối dock.', fill: '/usage' },
      { syntax: '/cancel', use: 'Huỷ task đang chạy (phần đã làm vẫn được commit).', avail: 'yes', fill: '/cancel' },
      { syntax: '/continue <số task> [chỉ dẫn]', use: 'Chạy tiếp task thêm một lượt, có thể kèm chỉ dẫn.', avail: 'part',
        note: 'Lượt chạy tiếp báo cáo về Telegram + Gmail.', fill: '/continue ' },
      { syntax: '/end <số task>', use: 'Kết thúc task đang chờ tiếp tục.', avail: 'yes', fill: '/end ' },
    ],
  },
  {
    title: 'Gửi / nhận file',
    about: 'PDF, Word, Excel, PowerPoint, ảnh; mỗi file ≤ 20 MB.',
    cmds: [
      { syntax: 'Gửi file kèm chú thích "/task <dự án> <việc>"', natural: true, avail: 'no',
        use: 'File thành tư liệu của task (thư mục tu-lieu/ trên nhánh task) và giao task luôn.',
        note: 'App chưa gửi file lên được.' },
      { syntax: 'Gửi file không chú thích', natural: true, avail: 'no',
        use: 'Souler hỏi: Thời khoá biểu / Lộ trình học / Tư liệu cho dự án / Bỏ.', note: 'App chưa gửi file lên được.' },
      { syntax: '/file <số task>', use: 'Xem và lấy lại file PDF / Word / Excel / PowerPoint task đã làm ra.', avail: 'part',
        note: 'Danh sách hiện trong app; bấm 📎 thì file được gửi về Telegram.', fill: '/file ' },
    ],
  },
  {
    title: 'Hỏi đáp',
    about: 'Telegram và app dùng chung một cuộc trò chuyện (cùng ngữ cảnh, cùng trí nhớ).',
    cmds: [
      { syntax: 'Nhắn tin thường (không có dấu /)', natural: true, use: 'Hỏi đáp với Souler, được tra web, không sửa file.',
        avail: 'yes' },
      { syntax: '/moi', use: 'Mở cuộc trò chuyện mới (cuộc cũ được tóm tắt, xem lại trong 30 ngày).', avail: 'yes',
        note: 'Trên app có nút "Cuộc trò chuyện mới" ở trang Hỏi đáp.', fill: '/moi' },
      { syntax: '/help', use: 'Hướng dẫn ngắn các lệnh.', avail: 'yes', note: 'Lời hướng dẫn viết cho Telegram.', fill: '/help' },
    ],
  },
  {
    title: 'Deadline',
    about: 'Nhắc trước 4 ngày, 2 ngày, 1 ngày, 5 giờ (sửa ở Cài đặt); bản tin 7:00 mỗi sáng.',
    cmds: [
      { syntax: '"Thứ 6 tuần sau 17h nộp báo cáo X"', natural: true,
        use: 'Nhắn tự nhiên: Souler nhận ra deadline, hỏi lại Lưu / Sửa / Bỏ.', avail: 'yes' },
      { syntax: '/deadline <nội dung>', use: 'Bắt buộc hiểu là deadline.', avail: 'yes',
        note: 'Trang Deadline có ô thêm nhanh và form sửa.', fill: '/deadline ' },
      { syntax: '/deadlines', use: 'Danh sách deadline đang chờ.', avail: 'yes', fill: '/deadlines' },
      { syntax: '/done <số>', use: 'Đánh dấu deadline đã xong.', avail: 'yes', fill: '/done ' },
      { syntax: '/sua <số> [nội dung]', use: 'Sửa deadline (tên, hạn, thời lượng làm...).', avail: 'yes', fill: '/sua ' },
      { syntax: '/xoa <số>', use: 'Xoá deadline.', avail: 'yes', fill: '/xoa ' },
    ],
  },
  {
    title: 'Thời gian biểu',
    about: 'Souler xếp việc vào giờ trống; 21:00 gửi lịch ngày mai để duyệt, nhắc trước 10 phút mỗi khung.',
    cmds: [
      { syntax: 'Gửi file PDF thời khoá biểu, bấm "Thời khoá biểu"', natural: true, avail: 'no',
        use: 'Souler đọc lịch học, hỏi Lưu / Sửa / Bỏ. PDF mới thay toàn bộ lịch học cũ.', note: 'App chưa gửi file lên được.' },
      { syntax: '/lich', use: 'Lịch hôm nay (chưa duyệt thì Souler đề xuất).', avail: 'yes', fill: '/lich' },
      { syntax: '/lich mai', use: 'Lịch ngày mai.', avail: 'yes', note: 'Trang Lịch tuần có nút "Lập lịch ngày mai".',
        fill: '/lich mai' },
      { syntax: '/lich lai [mai]', use: 'Xếp lại lịch hôm nay (hoặc ngày mai) sau khi có thay đổi.', avail: 'yes',
        fill: '/lich lai' },
      { syntax: '/lichhoc', use: 'Xem thời khoá biểu và các giờ bận.', avail: 'yes', fill: '/lichhoc' },
      { syntax: '"Thứ 7 này 14h-17h mình bận"', natural: true, use: 'Nhắn tự nhiên để thêm giờ bận.', avail: 'yes' },
      { syntax: '/ban <nội dung>', use: 'Thêm giờ bận (một lần hoặc hằng tuần).', avail: 'yes', fill: '/ban ' },
      { syntax: '/xoa b<số>', use: 'Xoá một giờ bận.', avail: 'yes', fill: '/xoa b' },
      { syntax: '/viec [nội dung]', use: 'Thêm việc từ từ (không có hạn); không có nội dung thì xem danh sách.',
        avail: 'yes', fill: '/viec ' },
      { syntax: '/done v<số> · /sua v<số> · /xoa v<số>', use: 'Xong / sửa / xoá một việc từ từ.', avail: 'yes', fill: '/done v' },
    ],
  },
  {
    title: 'Lộ trình học',
    about: 'Buổi học xếp trước deadline, trong khung giờ ưa thích; bỏ lỡ một buổi thì cả lộ trình lùi một buổi.',
    cmds: [
      { syntax: 'Gửi file lộ trình kèm "hãy sắp xếp giờ học cho tôi"', natural: true, avail: 'no',
        use: 'Souler đọc lộ trình (PDF / Word), hỏi Lưu / Sửa / Bỏ rồi xếp từng buổi vào giờ trống. Không chú thích thì bấm "Lộ trình học".',
        note: 'App chưa gửi file lên được.' },
      { syntax: '/lotrinh', use: 'Tiến độ, buổi tiếp theo, ngày xong dự kiến.', avail: 'yes', fill: '/lotrinh' },
      { syntax: '/lotrinh mau', use: 'Lấy file Word mẫu để viết lộ trình (Souler đọc chính xác, không phải đoán).',
        avail: 'part', note: 'File mẫu được gửi về Telegram (bản sao: D:\\Souler\\docs\\mau-lo-trinh-hoc.docx).',
        fill: '/lotrinh mau' },
      { syntax: '/lotrinh sua <nội dung>', use: 'Sửa lộ trình đang học (giữ các buổi đã học), ví dụ "nghỉ Chủ Nhật".',
        avail: 'yes', fill: '/lotrinh sua ' },
      { syntax: '/lotrinh gio <HH:MM-HH:MM>', use: 'Đổi khung giờ học ưa thích.', avail: 'yes', fill: '/lotrinh gio ' },
      { syntax: '/lotrinh dung · /lotrinh tiep', use: 'Tạm dừng / học tiếp lộ trình.', avail: 'yes', fill: '/lotrinh dung' },
      { syntax: '/lotrinh xoa', use: 'Xoá lộ trình và các buổi học chưa tới giờ.', avail: 'yes', fill: '/lotrinh xoa' },
    ],
  },
  {
    title: 'Trí nhớ và báo cáo',
    about: 'Souler tự nhớ điều lâu dài về bạn khi hỏi đáp (💾 Đã nhớ, có nút Quên đi).',
    cmds: [
      { syntax: '/nho', use: 'Xem những gì Souler nhớ về bạn.', avail: 'yes', fill: '/nho' },
      { syntax: '/nho <nội dung>', use: 'Thêm một điều cần nhớ.', avail: 'yes', fill: '/nho ' },
      { syntax: '/nho code <nội dung>', use: 'Thêm điều cần nhớ về code (dùng cả trong /task).', avail: 'yes',
        fill: '/nho code ' },
      { syntax: '/nho xoa <số>', use: 'Xoá một điều đã nhớ.', avail: 'yes', fill: '/nho xoa ' },
      { syntax: '/tuan', use: 'Báo cáo tuần ngay (tự gửi tối Chủ Nhật).', avail: 'yes', fill: '/tuan' },
    ],
  },
];

const AVAIL: Record<Avail, { label: string; cls: string; long: string }> = {
  yes: { label: 'Hỏi đáp', cls: 'av yes', long: 'dùng được trong ô Hỏi đáp của app, trả lời hiện ngay trong app' },
  part: { label: 'Hỏi đáp: một phần', cls: 'av part', long: 'gõ được trong app, nhưng một phần kết quả gửi về Telegram' },
  no: { label: 'Chỉ Telegram', cls: 'av no', long: 'cần gửi file lên, app chưa làm được' },
};

type Filter = 'all' | 'app' | 'tg';

function fold(s: string): string {
  return s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();
}

/** Chữ điền sẵn để trang Hỏi đáp lấy khi mở (một lần). */
export const CHAT_DRAFT_KEY = 'souler.chatDraft';

export function CommandsPage({ onNavigate }: { onNavigate: (p: PageKey) => void }) {
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const q = fold(query.trim());

  const groups = GROUPS.map((g) => ({
    ...g,
    cmds: g.cmds.filter((c) => {
      if (filter === 'app' && c.avail === 'no') return false;
      if (filter === 'tg' && c.avail === 'yes') return false;
      return !q || fold(`${c.syntax} ${c.use} ${c.note ?? ''} ${g.title}`).includes(q);
    }),
  })).filter((g) => g.cmds.length);
  const total = GROUPS.reduce((n, g) => n + g.cmds.length, 0);
  const shown = groups.reduce((n, g) => n + g.cmds.length, 0);

  function use(fill: string) {
    remember(CHAT_DRAFT_KEY, fill);
    onNavigate('chat');
  }

  return (
    <div className="page-inner commands">
      <header className="page-head">
        <div className="head-text">
          <h1 className="page-title">Lệnh</h1>
          <p className="muted head-sub">
            {shown === total ? `${total} lệnh và cách nhắn` : `${shown} / ${total} mục`} · gõ trên Telegram hoặc trong ô Hỏi đáp của app
          </p>
        </div>
        <div className="head-actions">
          <label className="sr-only" htmlFor="cmd-q">Tìm lệnh</label>
          <input id="cmd-q" className="input sm cmd-search" placeholder="Tìm lệnh, ví dụ: lịch, deadline" value={query}
            onChange={(e) => setQuery(e.target.value)} />
          <ToggleGroup className="seg" aria-label="Lọc theo nơi dùng" value={[filter]}
            onValueChange={(v) => { if (v[0]) setFilter(v[0] as Filter); }}>
            <Toggle className="seg-item" value="all">Tất cả</Toggle>
            <Toggle className="seg-item" value="app">Dùng được ở Hỏi đáp</Toggle>
            <Toggle className="seg-item" value="tg">Cần Telegram</Toggle>
          </ToggleGroup>
        </div>
      </header>

      <ul className="cmd-legend" aria-label="Chú thích">
        {(Object.keys(AVAIL) as Avail[]).map((k) => (
          <li key={k}><span className={AVAIL[k].cls}>{AVAIL[k].label}</span><span className="muted small">{AVAIL[k].long}</span></li>
        ))}
      </ul>

      {groups.length === 0 && <p className="muted">Không có lệnh nào khớp "{query}".</p>}

      <div className="cmd-groups">
        {groups.map((g) => (
          <section key={g.title} className="surface cmd-group" aria-labelledby={`cg-${g.title}`}>
            <div className="cmd-group-head">
              <h2 id={`cg-${g.title}`} className="cmd-group-title">{g.title}</h2>
              <p className="muted small">{g.about}</p>
            </div>
            <ul className="cmd-list">
              {g.cmds.map((c) => (
                <li key={c.syntax} className="cmd-row">
                  <div className="cmd-main">
                    <span className={c.natural ? 'cmd-syntax natural' : 'cmd-syntax mono'}>{c.syntax}</span>
                    <span className="soft">{c.use}</span>
                    {c.note && <span className="faint small">{c.note}</span>}
                  </div>
                  <div className="cmd-side">
                    <span className={AVAIL[c.avail].cls}>{AVAIL[c.avail].label}</span>
                    {c.fill && c.avail !== 'no' && (
                      <button type="button" className="btn sm in" onClick={() => use(c.fill!)}
                        aria-label={`Dùng ${c.syntax} trong Hỏi đáp`}>
                        Dùng <Icon name="right" size={13} />
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
