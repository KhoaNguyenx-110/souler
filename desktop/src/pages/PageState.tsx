import type { Loaded } from '../util';

/** Lúc đang tải lần đầu, hoặc không nói chuyện được với Souler. */
export function PageState<T>({ loaded }: { loaded: Loaded<T> }) {
  if (loaded.loading && !loaded.error) {
    return <div className="page-inner"><p className="empty">Đang tải…</p></div>;
  }
  return (
    <div className="page-inner">
      <div className={`banner${loaded.offline ? '' : ' warn'}`} role="alert">
        <span>
          {loaded.offline
            ? 'App chưa kết nối được Souler. Souler có thể chưa chạy, hoặc đang khởi động lại.'
            : loaded.error}
        </span>
        <button className="btn sm" onClick={() => void loaded.reload()}>Thử lại</button>
      </div>
    </div>
  );
}
