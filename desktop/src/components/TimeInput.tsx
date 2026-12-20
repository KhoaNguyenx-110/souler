import { useEffect, useState } from 'react';

/** "9" -> "09:00", "930" -> "09:30", "1730" -> "17:30", "7:5" -> "07:05"; sai -> null. */
export function normalizeTime(raw: string): string | null {
  const t = raw.trim().replace(/[hg.]/gi, ':');
  let h: number;
  let m: number;
  let mm: RegExpExecArray | null;
  if ((mm = /^(\d{1,2}):(\d{1,2})$/.exec(t))) {
    h = Number(mm[1]);
    m = Number(mm[2]);
  } else if ((mm = /^(\d{1,2})$/.exec(t))) {
    h = Number(mm[1]);
    m = 0;
  } else if ((mm = /^(\d{1,2})(\d{2})$/.exec(t))) {
    h = Number(mm[1]);
    m = Number(mm[2]);
  } else {
    return null;
  }
  if (h > 23 || m > 59) return null;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
}

/**
 * Ô nhập giờ 24 giờ (HH:MM). Không dùng <input type="time"> vì ô đó theo định dạng vùng của Windows
 * (có thể ra 12 giờ "05:00 PM").
 */
export function TimeInput({ id, value, onChange, className = 'input sm mono w-time', disabled, label }: {
  id?: string;
  value: string;
  onChange: (v: string) => void;
  className?: string;
  disabled?: boolean;
  label?: string;
}) {
  const [text, setText] = useState(value);
  const [bad, setBad] = useState(false);
  useEffect(() => {
    setText(value);
    setBad(false);
  }, [value]);

  function commit() {
    const v = normalizeTime(text);
    if (v === null) {
      setBad(true);
      return;
    }
    setBad(false);
    setText(v);
    if (v !== value) onChange(v);
  }

  return (
    <input id={id} className={`${className}${bad ? ' bad' : ''}`} value={text} disabled={disabled} inputMode="numeric"
      maxLength={5} placeholder="HH:MM" aria-label={label} aria-invalid={bad || undefined}
      onChange={(e) => {
        setText(e.target.value);
        const v = normalizeTime(e.target.value);
        if (v !== null && /^\d{1,2}:\d{2}$/.test(e.target.value.trim())) {
          setBad(false);
          if (v !== value) onChange(v);
        }
      }}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit(); }} />
  );
}
