// frontend/src/hooks/useJobsSocket.ts
import { useCallback, useEffect, useRef, useState } from 'react';
import { clampPercent, toNumber } from '../lib/format';
import type { Job, JobStatus } from '../components/QueueRow';

export type ConnState = 'connecting' | 'open' | 'reconnecting' | 'offline';

interface Options {
  /** e.g. "" for same-origin, or "http://127.0.0.1:8765" */
  baseUrl?: string;
  /** Flush at most this often (ms). Progress hooks can fire 20×/s. */
  flushIntervalMs?: number;
  /** Force a reconnect if no message arrives in this window. */
  staleTimeoutMs?: number;
  maxWsAttempts?: number;
}

interface Result {
  jobs: Record<string, Job>;
  state: ConnState;
  transport: 'websocket' | 'sse' | null;
  reconnectNow: () => void;
  /** Merge a job locally (e.g. right after POST /api/jobs) before WS catches up. */
  upsertJob: (patch: Partial<Job> & { id: string }) => void;
  removeJob: (id: string) => void;
}

const TERMINAL: JobStatus[] = ['done', 'error', 'cancelled'];
const RESET_PROGRESS_ON: JobStatus[] = ['queued', 'retry'];

export function useJobsSocket(options: Options = {}): Result {
  const {
    baseUrl = '',
    flushIntervalMs = 120,
    staleTimeoutMs = 45_000,
    maxWsAttempts = 4,
  } = options;

  const [jobs, setJobs] = useState<Record<string, Job>>({});
  const [state, setState] = useState<ConnState>('connecting');
  const [transport, setTransport] = useState<'websocket' | 'sse' | null>(null);

  const pending = useRef(new Map<string, Partial<Job>>());
  const flushTimer = useRef<number | null>(null);
  const attempts = useRef(0);
  const ws = useRef<WebSocket | null>(null);
  const sse = useRef<EventSource | null>(null);
  const retryTimer = useRef<number | null>(null);
  const staleTimer = useRef<number | null>(null);
  const closedByUs = useRef(false);
  const generation = useRef(0);

  /* ---------- batched state commit ---------- */

  const flush = useCallback(() => {
    flushTimer.current = null;
    if (pending.current.size === 0) return;
    const batch = pending.current;
    pending.current = new Map();

    setJobs((prev) => {
      const next = { ...prev };
      batch.forEach((patch, id) => {
        const old = next[id];
        const merged: Job = {
          ...old,
          ...patch,
          id,
          url: patch.url ?? old?.url ?? '',
          status: (patch.status ?? old?.status ?? 'queued') as JobStatus,
        };

        // Monotonic progress: ignore backwards jitter from yt-dlp fragment hooks,
        // but allow a real reset when the job is requeued/retried.
        const oldPct = clampPercent(old?.percent);
        const newPct = clampPercent(patch.percent);
        if (RESET_PROGRESS_ON.includes(merged.status)) {
          merged.percent = newPct ?? 0;
        } else if (oldPct !== null && newPct !== null && newPct < oldPct - 1) {
          merged.percent = oldPct;
        } else {
          merged.percent = newPct ?? oldPct ?? null;
        }

        if (merged.status === 'done') {
          merged.percent = 100;
          merged.speed = null;
          merged.eta = null;
        }
        if (TERMINAL.includes(merged.status)) {
          merged.speed = merged.speed ?? null;
        }

        next[id] = merged;
      });
      return next;
    });
  }, []);

  const enqueue = useCallback((patch: Partial<Job> & { id: string }) => {
    const prev = pending.current.get(patch.id);
    pending.current.set(patch.id, prev ? { ...prev, ...patch } : patch);
    if (flushTimer.current === null) {
      flushTimer.current = window.setTimeout(flush, flushIntervalMs);
    }
  }, [flush, flushIntervalMs]);

  /* ---------- message normalisation ---------- */

  const handleRaw = useCallback((raw: string) => {
    let data: any;
    try { data = JSON.parse(raw); } catch { return; }

    const records: any[] = Array.isArray(data)
      ? data
      : Array.isArray(data?.jobs) ? data.jobs
      : [data];

    for (const r of records) {
      const id = r?.job_id ?? r?.id;
      if (!id) continue;
      enqueue({
        id: String(id),
        url: r.url ?? undefined,
        title: r.title ?? undefined,
        thumbnail: r.thumbnail ?? undefined,
        kind: r.kind ?? undefined,
        quality: r.quality ?? undefined,
        videoOnly: r.video_only ?? r.videoOnly ?? undefined,
        status: (r.status ?? undefined) as JobStatus | undefined,
        percent: r.percent === undefined ? undefined : clampPercent(r.percent),
        speed: r.speed === undefined ? undefined : toNumber(r.speed),
        eta: r.eta === undefined ? undefined : toNumber(r.eta),
        stage: r.stage ?? undefined,
        totalBytes: r.total_bytes ?? r.totalBytes ?? r.filesize ?? undefined,
        downloadedBytes: r.downloaded_bytes ?? r.downloadedBytes ?? undefined,
        error: r.error ?? undefined,
        savedPath: r.saved_path ?? r.savedPath ?? undefined,
        outputPath: r.output_path ?? r.outputPath ?? r.saved_path ?? undefined,
      });
    }
  }, [enqueue]);

  /* ---------- connection lifecycle ---------- */

  const armStaleTimer = useCallback((onStale: () => void) => {
    if (staleTimer.current) window.clearTimeout(staleTimer.current);
    staleTimer.current = window.setTimeout(onStale, staleTimeoutMs);
  }, [staleTimeoutMs]);

  const teardown = useCallback(() => {
    closedByUs.current = true;
    if (retryTimer.current) { window.clearTimeout(retryTimer.current); retryTimer.current = null; }
    if (staleTimer.current) { window.clearTimeout(staleTimer.current); staleTimer.current = null; }
    if (flushTimer.current) { window.clearTimeout(flushTimer.current); flushTimer.current = null; }
    if (ws.current) { ws.current.onclose = null; ws.current.close(); ws.current = null; }
    if (sse.current) { sse.current.close(); sse.current = null; }
  }, []);

  const connect = useCallback(() => {
    const myGen = ++generation.current;
    closedByUs.current = false;

    const isStale = () => myGen !== generation.current;

    const scheduleRetry = () => {
      if (closedByUs.current || isStale()) return;
      attempts.current += 1;
      setState(attempts.current > maxWsAttempts + 2 ? 'offline' : 'reconnecting');
      const base = Math.min(15_000, 500 * 2 ** Math.min(attempts.current, 5));
      const delay = base + Math.random() * 400; // jitter avoids thundering herd
      retryTimer.current = window.setTimeout(connect, delay);
    };

    const useSse = attempts.current >= maxWsAttempts || typeof WebSocket === 'undefined';

    if (useSse) {
      try {
        const es = new EventSource(`${baseUrl}/api/jobs-stream`);
        sse.current = es;
        setTransport('sse');
        es.onopen = () => {
          if (isStale()) { es.close(); return; }
          attempts.current = 0;
          setState('open');
          armStaleTimer(() => { es.close(); scheduleRetry(); });
        };
        es.onmessage = (ev) => {
          if (isStale()) return;
          handleRaw(ev.data);
          armStaleTimer(() => { es.close(); scheduleRetry(); });
        };
        es.onerror = () => { es.close(); sse.current = null; scheduleRetry(); };
      } catch { scheduleRetry(); }
      return;
    }

    try {
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const origin = baseUrl
        ? baseUrl.replace(/^http/, 'ws')
        : `${proto}://${window.location.host}`;
      const socket = new WebSocket(`${origin}/ws/jobs`);
      ws.current = socket;
      setTransport('websocket');
      setState(attempts.current === 0 ? 'connecting' : 'reconnecting');

      socket.onopen = () => {
        if (isStale()) { socket.close(); return; }
        attempts.current = 0;
        setState('open');
        armStaleTimer(() => { socket.close(); });
      };
      socket.onmessage = (ev) => {
        if (isStale()) return;
        handleRaw(typeof ev.data === 'string' ? ev.data : '');
        armStaleTimer(() => { socket.close(); });
      };
      socket.onerror = () => { /* onclose handles retry */ };
      socket.onclose = () => {
        ws.current = null;
        scheduleRetry();
      };
    } catch { scheduleRetry(); }
  }, [baseUrl, handleRaw, armStaleTimer, maxWsAttempts]);

  useEffect(() => {
    connect();
    return teardown; // StrictMode double-mount is safe: gen bump invalidates gen #1
  }, [connect, teardown]);

  /* Laptop wake / tab refocus: reconnect immediately instead of waiting. */
  useEffect(() => {
    const kick = () => {
      if (document.visibilityState !== 'visible') return;
      const wsDead = !ws.current || ws.current.readyState > WebSocket.OPEN;
      const sseDead = !sse.current || sse.current.readyState === 2;
      if (wsDead && sseDead) {
        attempts.current = 0;
        if (retryTimer.current) window.clearTimeout(retryTimer.current);
        connect();
      }
    };
    document.addEventListener('visibilitychange', kick);
    window.addEventListener('online', kick);
    return () => {
      document.removeEventListener('visibilitychange', kick);
      window.removeEventListener('online', kick);
    };
  }, [connect]);

  const reconnectNow = useCallback(() => {
    attempts.current = 0;
    if (retryTimer.current) window.clearTimeout(retryTimer.current);
    if (ws.current) { ws.current.onclose = null; ws.current.close(); ws.current = null; }
    if (sse.current) { sse.current.close(); sse.current = null; }
    setState('connecting');
    connect();
  }, [connect]);

  const upsertJob = useCallback((patch: Partial<Job> & { id: string }) => {
    enqueue(patch);
    flush();
  }, [enqueue, flush]);

  const removeJob = useCallback((id: string) => {
    pending.current.delete(id);
    setJobs((prev) => {
      if (!(id in prev)) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });
  }, []);

  return { jobs, state, transport, reconnectNow, upsertJob, removeJob };
}
