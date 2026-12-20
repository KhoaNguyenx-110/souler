import { Fragment, type ReactNode } from 'react';

// Hiện câu trả lời của Souler: khối ```code```, `code`, **đậm**, gạch đầu dòng. Không dùng innerHTML.

function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    if (tok.startsWith('`')) {
      out.push(<code key={`${key}-${i++}`} className="rt-code">{tok.slice(1, -1)}</code>);
    } else {
      out.push(<strong key={`${key}-${i++}`} className="rt-strong">{tok.slice(2, -2)}</strong>);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function paragraphs(block: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  block.split(/\n{2,}/).forEach((para, pi) => {
    const lines = para.split('\n').filter((l) => l.trim() !== '');
    if (!lines.length) return;
    const bullets = lines.every((l) => /^\s*([-*•]|\d+[.)])\s+/.test(l));
    if (bullets) {
      out.push(
        <ul key={`${key}-${pi}`} className="rt-list">
          {lines.map((l, li) => (
            <li key={li}>{inline(l.replace(/^\s*([-*•]|\d+[.)])\s+/, ''), `${key}-${pi}-${li}`)}</li>
          ))}
        </ul>,
      );
    } else {
      out.push(
        <p key={`${key}-${pi}`} className="rt-p">
          {lines.map((l, li) => (
            <Fragment key={li}>
              {li > 0 && <br />}
              {inline(l, `${key}-${pi}-${li}`)}
            </Fragment>
          ))}
        </p>,
      );
    }
  });
  return out;
}

export function RichText({ text }: { text: string }) {
  const parts = text.split(/```[\w-]*\n?/);
  return (
    <div className="rt">
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <pre key={i} className="rt-pre">{part.replace(/\n$/, '')}</pre>
        ) : (
          <Fragment key={i}>{paragraphs(part, String(i))}</Fragment>
        ),
      )}
    </div>
  );
}
