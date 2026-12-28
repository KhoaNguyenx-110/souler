// Icon nét mảnh tự vẽ (không dùng emoji).
const PATHS = {
  today: 'M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  week: 'M4 6h16v14H4zM4 10h16M9 3v4M15 3v4',
  deadline: 'M5 21V4M5 4h12l-2.5 4 2.5 4H5',
  chat: 'M4 5h16v11H9l-5 4z',
  commands: 'M4 5h16v14H4zM8 10l2.5 2L8 14M13 14h3',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  edit: 'M4 20h4L19 9l-4-4L4 16z',
  left: 'M15 6l-6 6 6 6',
  right: 'M9 6l6 6-6 6',
  send: 'M5 12h13M13 6l6 6-6 6',
  close: 'M6 6l12 12M18 6L6 18',
  bookmark: 'M6 4h12v16l-6-4-6 4z',
  plus: 'M12 5v14M5 12h14',
  down: 'M6 9l6 6 6-6',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6',
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16, stroke = 2, color = 'currentColor' }: {
  name: IconName;
  size?: number;
  stroke?: number;
  color?: string;
}) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function StatusGlyph({ size = 20, color = 'var(--teal)' }: { size?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="8" stroke={color} strokeWidth="1.6" />
      <circle cx="12" cy="12" r="2.8" fill={color} />
    </svg>
  );
}
