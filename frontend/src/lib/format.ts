// frontend/src/lib/format.ts

/** yt-dlp sometimes emits ANSI-coloured strings or nulls; normalise to number. */
export function toNumber(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v === 'string') {
    const cleaned = v.replace(/\u001b\[[0-9;]*m/g, '').replace(/[^\d.\-]/g, '');
    const n = parseFloat(cleaned);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

export function clampPercent(v: unknown): number | null {
  const n = toNumber(v);
  if (n === null) return null;
  return Math.min(100, Math.max(0, n));
}

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB'];

export function formatBytes(bytes?: unknown, digits = 1): string {
  const n = toNumber(bytes);
  if (n === null || n < 0) return '—';
  let v = n, i = 0;
  while (v >= 1024 && i < UNITS.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i === 0 ? 0 : digits)} ${UNITS[i]}`;
}

export function formatSpeed(bytesPerSec?: unknown): string {
  const n = toNumber(bytesPerSec);
  if (n === null || n <= 0) return '—';
  return `${formatBytes(n)}/s`;
}

export function formatEta(seconds?: unknown): string {
  const n = toNumber(seconds);
  if (n === null || n < 0 || n > 60 * 60 * 24) return '—';
  const s = Math.round(n);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
  if (m > 0) return `${m}m ${String(sec).padStart(2, '0')}s`;
  return `${sec}s`;
}

export function formatDuration(seconds?: unknown): string {
  const n = toNumber(seconds);
  if (n === null || n < 0) return '—';
  const s = Math.round(n);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(h > 0 ? 2 : 1, '0');
  return h > 0
    ? `${h}:${mm}:${String(sec).padStart(2, '0')}`
    : `${mm}:${String(sec).padStart(2, '0')}`;
}

/** Keeps head and tail so "C:\Users\...\very long name.mp4" stays readable. */
export function truncateMiddle(s: string, max = 64): string {
  if (!s || s.length <= max) return s ?? '';
  const keep = max - 1;
  const head = Math.ceil(keep * 0.6);
  const tail = keep - head;
  return `${s.slice(0, head)}…${s.slice(s.length - tail)}`;
}

/** Accepts messy pasted input: newlines, spaces, quotes, angle brackets. */
export function extractUrls(raw: string): string[] {
  if (!raw) return [];
  return Array.from(
    new Set(
      raw
        .split(/[\s,\n\r]+/)
        .map((t) => t.trim().replace(/^[<"'(]+|[>"')]+$/g, ''))
        .filter((t) => /^https?:\/\/\S+\.\S+/i.test(t))
    )
  );
}

/** Loose equality so ?si=… tracking params don't create duplicate jobs. */
export function canonicalUrl(url: string): string {
  try {
    const u = new URL(url);
    u.hash = '';
    const keep = new Set(['v', 'list', 'index', 't', 'start']);
    for (const k of Array.from(u.searchParams.keys())) {
      if (!keep.has(k)) u.searchParams.delete(k);
    }
    u.hostname = u.hostname.replace(/^www\./, '').replace(/^m\./, '');
    if (u.hostname === 'youtu.be') {
      const id = u.pathname.slice(1);
      return `youtube.com/watch?v=${id}`;
    }
    return `${u.hostname}${u.pathname}${u.search}`.replace(/\/$/, '');
  } catch {
    return url.trim().toLowerCase();
  }
}
