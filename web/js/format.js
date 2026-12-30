/** Escaping, URL sanitization, safe Markdown rendering, and numeric formatting. */

const HTML_MAP = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

export function esc(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, ch => HTML_MAP[ch]);
}

/** Allow strictly http:// or https:// external links without whitespace or control chars. */
export function safeUrl(raw) {
  if (typeof raw !== 'string') return '';
  const trimmed = raw.trim();
  if (!/^https?:\/\//i.test(trimmed)) return '';
  if (/[\s<>"'\x00-\x1f]/.test(trimmed)) return '';
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return '';
    if (!parsed.hostname) return '';
    return parsed.href;
  } catch {
    return '';
  }
}

export function externalLink(url, label) {
  const clean = safeUrl(url);
  const text = esc(label || url || '查看原文');
  if (!clean) return text;
  return `<a href="${esc(clean)}" target="_blank" rel="noopener noreferrer">${text} ↗</a>`;
}

export function inlineMarkdown(text) {
  let out = esc(text);
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/gi, (_, label, href) => {
    const unescapedHref = href.replace(/&amp;/g, '&');
    const clean = safeUrl(unescapedHref);
    if (!clean) return label;
    return `<a href="${esc(clean)}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
  });
  return out;
}

export function markdown(text) {
  const lines = String(text ?? '').replace(/\r/g, '').split('\n');
  let html = '';
  let listType = '';
  let codeLines = null;

  const closeList = () => {
    if (listType) {
      html += `</${listType}>`;
      listType = '';
    }
  };

  const splitCells = line =>
    line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith('```')) {
      closeList();
      if (codeLines !== null) {
        html += `<pre><code>${esc(codeLines.join('\n'))}</code></pre>`;
        codeLines = null;
      } else {
        codeLines = [];
      }
      continue;
    }
    if (codeLines !== null) {
      codeLines.push(line);
      continue;
    }

    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      /^\s*\|?\s*:?-+:?\s*\|[\s|:\-]*$/.test(lines[i + 1])
    ) {
      closeList();
      const heads = splitCells(line);
      html += `<div class="table-wrap"><table><thead><tr>${heads
        .map(cell => `<th>${inlineMarkdown(cell)}</th>`)
        .join('')}</tr></thead><tbody>`;
      i += 2;
      while (i < lines.length && lines[i].includes('|')) {
        const row = splitCells(lines[i]);
        html += `<tr>${row.map(cell => `<td>${inlineMarkdown(cell)}</td>`).join('')}</tr>`;
        i++;
      }
      i--;
      html += '</tbody></table></div>';
      continue;
    }

    const listMatch = line.match(/^\s*(?:([-*])|\d+[.)])\s+(.+)$/);
    if (listMatch) {
      const nextType = listMatch[1] ? 'ul' : 'ol';
      if (listType !== nextType) {
        closeList();
        listType = nextType;
        html += `<${listType}>`;
      }
      html += `<li>${inlineMarkdown(listMatch[2])}</li>`;
      continue;
    }

    closeList();
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    if (heading) {
      html += `<h3>${inlineMarkdown(heading[1])}</h3>`;
    } else if (line.startsWith('> ')) {
      html += `<blockquote>${inlineMarkdown(line.slice(2))}</blockquote>`;
    } else if (/^\s*[-*_]{3,}\s*$/.test(line)) {
      html += '<hr>';
    } else if (line.trim()) {
      html += `<p>${inlineMarkdown(line)}</p>`;
    }
  }

  closeList();
  if (codeLines !== null) {
    html += `<pre><code>${esc(codeLines.join('\n'))}</code></pre>`;
  }
  return html;
}

export function prettyNumber(value, fallback = '未知') {
  if (value === null || value === undefined || value === '') return fallback;
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return num.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

export function formatMinutesAsHours(minutes, fallback = '未知') {
  if (minutes === null || minutes === undefined || !Number.isFinite(Number(minutes))) {
    return fallback;
  }
  return `${prettyNumber(Number(minutes) / 60)} h`;
}

export function formatHours(hours, fallback = '未知') {
  if (hours === null || hours === undefined || !Number.isFinite(Number(hours))) {
    return fallback;
  }
  return `${prettyNumber(Number(hours))} h`;
}

export function sanitizeFilename(raw, fallback = 'JNIT-报告') {
  const cleaned = String(raw || '')
    .replace(/[\\/:*?"<>|\x00-\x1f]+/g, '-')
    .replace(/\s+/g, ' ')
    .trim();
  return cleaned || fallback;
}

export function byteLength(str) {
  return new TextEncoder().encode(String(str)).length;
}
