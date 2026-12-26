// frontend/src/components/Toast.tsx
import React, {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react';

export type ToastVariant = 'info' | 'success' | 'warning' | 'error';

export interface ToastOptions {
  title?: string;
  message: string;
  variant?: ToastVariant;
  /** ms; 0 = sticky until dismissed. Errors default to sticky. */
  duration?: number;
  /** Optional extra lines, e.g. per-file auto-save failures. */
  details?: string[];
  action?: { label: string; onClick: () => void };
}

interface ToastItem extends ToastOptions {
  id: number;
  variant: ToastVariant;
  duration: number;
}

interface ToastApi {
  toast: (o: ToastOptions) => number;
  success: (message: string, o?: Partial<ToastOptions>) => number;
  error: (message: string, o?: Partial<ToastOptions>) => number;
  warning: (message: string, o?: Partial<ToastOptions>) => number;
  info: (message: string, o?: Partial<ToastOptions>) => number;
  dismiss: (id: number) => void;
  clear: () => void;
}

const ToastCtx = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const ctx = useContext(ToastCtx);
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>');
  return ctx;
}

const MAX_VISIBLE = 4;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    const t = timers.current.get(id);
    if (t) { window.clearTimeout(t); timers.current.delete(id); }
    setItems((prev) => prev.filter((i) => i.id !== id));
  }, []);

  const toast = useCallback((o: ToastOptions) => {
    const variant = o.variant ?? 'info';
    const duration = o.duration ?? (variant === 'error' ? 0 : 4200);
    const id = nextId.current++;
    const item: ToastItem = { ...o, id, variant, duration };
    setItems((prev) => [...prev.slice(-(MAX_VISIBLE - 1)), item]);
    if (duration > 0) {
      timers.current.set(id, window.setTimeout(() => dismiss(id), duration));
    }
    return id;
  }, [dismiss]);

  useEffect(() => () => {
    timers.current.forEach((t) => window.clearTimeout(t));
    timers.current.clear();
  }, []);

  const api = useMemo<ToastApi>(() => ({
    toast,
    success: (m, o) => toast({ ...o, message: m, variant: 'success' }),
    error:   (m, o) => toast({ ...o, message: m, variant: 'error' }),
    warning: (m, o) => toast({ ...o, message: m, variant: 'warning' }),
    info:    (m, o) => toast({ ...o, message: m, variant: 'info' }),
    dismiss,
    clear: () => setItems([]),
  }), [toast, dismiss]);

  return (
    <ToastCtx.Provider value={api}>
      {children}
      <ToastViewport items={items} onDismiss={dismiss} />
    </ToastCtx.Provider>
  );
}

const ACCENT: Record<ToastVariant, string> = {
  info: 'var(--accent)', success: 'var(--ok)', warning: 'var(--warn)', error: 'var(--err)',
};
const GLYPH: Record<ToastVariant, string> = {
  info: 'i', success: '✓', warning: '!', error: '×',
};

function ToastViewport({ items, onDismiss }: {
  items: ToastItem[]; onDismiss: (id: number) => void;
}) {
  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      style={{
        position: 'fixed', right: 16, bottom: 16, zIndex: 9999,
        display: 'flex', flexDirection: 'column', gap: 10,
        width: 'min(420px, calc(100vw - 32px))', pointerEvents: 'none',
      }}
    >
      {items.map((t) => (
        <div
          key={t.id}
          role={t.variant === 'error' ? 'alert' : 'status'}
          style={{
            pointerEvents: 'auto',
            background: 'var(--bg-elev-2)',
            border: '1px solid var(--border)',
            borderLeft: `3px solid ${ACCENT[t.variant]}`,
            borderRadius: 'var(--radius)',
            boxShadow: 'var(--shadow-2)',
            padding: '10px 12px',
            display: 'grid',
            gridTemplateColumns: 'auto 1fr auto',
            gap: 10,
            animation: 'gt-toast-in var(--dur) var(--ease)',
          }}
        >
          <span
            aria-hidden
            style={{
              width: 20, height: 20, borderRadius: 99, flexShrink: 0,
              display: 'grid', placeItems: 'center', marginTop: 1,
              background: ACCENT[t.variant], color: '#07090e',
              fontSize: 12, fontWeight: 700,
            }}
          >
            {GLYPH[t.variant]}
          </span>

          <div style={{ minWidth: 0 }}>
            {t.title && (
              <div style={{ fontWeight: 600, marginBottom: 2 }}>{t.title}</div>
            )}
            <div style={{ color: 'var(--text-dim)', wordBreak: 'break-word' }} data-selectable>
              {t.message}
            </div>

            {!!t.details?.length && (
              <details style={{ marginTop: 6 }}>
                <summary style={{ cursor: 'pointer', color: 'var(--text-faint)', fontSize: 12 }}>
                  {t.details.length} detail{t.details.length === 1 ? '' : 's'}
                </summary>
                <ul
                  data-selectable
                  style={{
                    margin: '6px 0 0', paddingLeft: 16, fontSize: 12,
                    color: 'var(--text-faint)', maxHeight: 140, overflow: 'auto',
                  }}
                >
                  {t.details.map((d, i) => (
                    <li key={i} style={{ wordBreak: 'break-all' }}>{d}</li>
                  ))}
                </ul>
              </details>
            )}

            {t.action && (
              <button
                onClick={() => { t.action!.onClick(); onDismiss(t.id); }}
                style={{
                  marginTop: 8, background: 'transparent', border: 'none',
                  color: ACCENT[t.variant], cursor: 'pointer', padding: 0,
                  font: 'inherit', fontWeight: 600,
                }}
              >
                {t.action.label}
              </button>
            )}
          </div>

          <button
            aria-label="Dismiss notification"
            onClick={() => onDismiss(t.id)}
            style={{
              background: 'transparent', border: 'none', color: 'var(--text-faint)',
              cursor: 'pointer', fontSize: 16, lineHeight: 1, padding: 2,
              alignSelf: 'start', borderRadius: 'var(--radius-sm)',
            }}
          >
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
