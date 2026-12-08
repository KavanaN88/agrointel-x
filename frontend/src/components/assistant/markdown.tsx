import type { ReactNode } from "react";

/** Small, safe markdown renderer (headings, bold/italic, inline code, bullet and numbered lists, tables). It builds React elements only;
 *  no HTML from the model is ever injected. */
function inline(s: string, k: string): ReactNode[] {
  const out: ReactNode[] = []; const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g; let last = 0; let m: RegExpExecArray | null; let i = 0;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const t = m[0];
    out.push(t.startsWith("**") ? <strong key={`${k}${i++}`}>{t.slice(2, -2)}</strong> : t.startsWith("`") ? <code key={`${k}${i++}`}>{t.slice(1, -1)}</code> : <em key={`${k}${i++}`}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}
const cells = (l: string) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const isSep = (l: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);

export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r/g, "").split("\n"); const out: ReactNode[] = []; let i = 0; let n = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    if (l.includes("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      const head = cells(l); const rows: string[][] = []; i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push(<div className="as-tbl" key={n++}><table><thead><tr>{head.map((h, j) => <th key={j}>{inline(h, `h${j}`)}</th>)}</tr></thead>
        <tbody>{rows.map((r, a) => <tr key={a}>{r.map((c, b) => <td key={b}>{inline(c, `c${a}${b}`)}</td>)}</tr>)}</tbody></table></div>);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(l);
    if (h) { out.push(<h5 key={n++}>{inline(h[2], `h${n}`)}</h5>); i++; continue; }
    if (/^\s*[-*•]\s+/.test(l)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*•]\s+/, ""));
      out.push(<ul key={n++}>{items.map((x, j) => <li key={j}>{inline(x, `u${j}`)}</li>)}</ul>); continue;
    }
    if (/^\s*\d+[.)]\s+/.test(l)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*\d+[.)]\s+/, ""));
      out.push(<ol key={n++}>{items.map((x, j) => <li key={j}>{inline(x, `o${j}`)}</li>)}</ol>); continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i]) && !/^#{1,4}\s/.test(lines[i]) && !(lines[i].includes("|") && isSep(lines[i + 1] ?? ""))) para.push(lines[i++]);
    out.push(<p key={n++}>{para.map((x, j) => <span key={j}>{j > 0 && <br />}{inline(x, `p${j}`)}</span>)}</p>);
  }
  return <div className="as-md">{out}</div>;
}

/** Plain text for reading aloud: no markdown symbols. */
export const plain = (s: string) => s.replace(/\*\*([^*]+)\*\*/g, "$1").replace(/[`#*_>|]/g, " ").replace(/\n{2,}/g, ". ").replace(/\s+/g, " ").trim();
