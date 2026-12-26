// frontend/src/components/ui.tsx
import React from 'react';
import { motion } from 'framer-motion';
import { ChevronDown, Download, Sun, Moon, Settings2 } from 'lucide-react';
import { clampPercent } from '../lib/format';

export { QueueRow } from './QueueRow';
export type { Job, JobStatus } from './QueueRow';

/* ============================== TopBar ============================== */

export function TopBar({ theme, onTheme, onSettings }: { theme: string; onTheme: () => void; onSettings: () => void }) {
  return (
    <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-3" role="banner">
      <div className="flex items-center gap-2.5">
        <span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-emberdark via-ember to-gold text-white shadow-card" aria-hidden>
          <Download size={18} strokeWidth={2.5} />
        </span>
        <div>
          <p className="text-lg font-extrabold tracking-tight">
            Grab<span className="text-ember">Tube</span>
          </p>
          <p className="-mt-1 text-[11px] uppercase tracking-[0.2em] text-gold">fast downloader</p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <button className="btn-ghost" onClick={onTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
          {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
        </button>
        <button className="btn-ghost" onClick={onSettings} aria-label="Open settings">
          <Settings2 size={16} />
        </button>
      </div>
    </header>
  );
}

/* ============================== Button ============================== */

type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
type ButtonSize = 'sm' | 'md';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leftIcon?: React.ReactNode;
  fullWidth?: boolean;
}

const VARIANT_STYLES: Record<ButtonVariant, React.CSSProperties> = {
  primary:   { background: 'var(--accent)',   color: 'var(--accent-fg)', borderColor: 'transparent' },
  secondary: { background: 'var(--bg-elev-2)', color: 'var(--text)',     borderColor: 'var(--border-strong)' },
  ghost:     { background: 'transparent',     color: 'var(--text-dim)',  borderColor: 'transparent' },
  danger:    { background: 'transparent',     color: 'var(--err)',       borderColor: 'var(--err)' },
};

export function Button({
  variant = 'secondary', size = 'md', loading = false,
  leftIcon, fullWidth, disabled, children, style, onClick, ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;
  return (
    <button
      {...rest}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      onClick={isDisabled ? undefined : onClick}
      style={{
        display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 8,
        height: size === 'sm' ? 30 : 38,
        padding: size === 'sm' ? '0 10px' : '0 14px',
        width: fullWidth ? '100%' : undefined,
        borderRadius: 'var(--radius-sm)',
        border: '1px solid',
        font: 'inherit',
        fontSize: size === 'sm' ? 13 : 14,
        fontWeight: 600,
        cursor: isDisabled ? 'not-allowed' : 'pointer',
        opacity: isDisabled ? 0.55 : 1,
        transition: `background var(--dur) var(--ease), opacity var(--dur) var(--ease), transform var(--dur) var(--ease)`,
        whiteSpace: 'nowrap',
        ...VARIANT_STYLES[variant],
        ...style,
      }}
    >
      {loading ? <Spinner size={size === 'sm' ? 12 : 14} /> : leftIcon}
      {children}
    </button>
  );
}

export function IconButton({
  label, children, ...rest
}: ButtonProps & { label: string }) {
  return (
    <Button
      {...rest}
      variant={rest.variant ?? 'ghost'}
      size={rest.size ?? 'sm'}
      aria-label={label}
      title={label}
      style={{ width: 30, padding: 0, ...rest.style }}
    >
      {children}
    </Button>
  );
}

/* ============================== Spinner ============================== */

export function Spinner({ size = 14 }: { size?: number }) {
  return (
    <span
      aria-hidden
      style={{
        width: size, height: size, flexShrink: 0,
        border: '2px solid currentColor',
        borderTopColor: 'transparent',
        borderRadius: '50%',
        display: 'inline-block',
        animation: 'gt-spin .7s linear infinite',
      }}
    />
  );
}

/* ============================== Badge ============================== */

export function Badge({
  children, tone = 'neutral', title,
}: {
  children: React.ReactNode;
  tone?: 'neutral' | 'accent' | 'ok' | 'warn' | 'err';
  title?: string;
}) {
  const map = {
    neutral: ['var(--bg-elev-2)', 'var(--text-dim)', 'var(--border)'],
    accent:  ['rgba(79,140,255,.12)', 'var(--accent)', 'rgba(79,140,255,.35)'],
    ok:      ['rgba(52,211,153,.12)', 'var(--ok)',     'rgba(52,211,153,.35)'],
    warn:    ['rgba(251,191,36,.12)', 'var(--warn)',   'rgba(251,191,36,.35)'],
    err:     ['rgba(248,113,113,.12)','var(--err)',    'rgba(248,113,113,.35)'],
  }[tone];

  return (
    <span
      title={title}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 5,
        height: 22, padding: '0 8px', borderRadius: 99,
        background: map[0], color: map[1], border: `1px solid ${map[2]}`,
        fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap',
      }}
    >
      {children}
    </span>
  );
}

/* ============================== Card ============================== */

export function Card({
  title, actions, children, padded = true,
}: {
  title?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  padded?: boolean;
}) {
  return (
    <section
      style={{
        background: 'var(--bg-elev)',
        border: '1px solid var(--border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-1)',
        overflow: 'hidden',
      }}
    >
      {(title || actions) && (
        <header
          style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            gap: 12, padding: '10px 14px',
            borderBottom: '1px solid var(--border)',
            background: 'var(--bg-elev-2)',
          }}
        >
          <h2 style={{ margin: 0, fontSize: 13, fontWeight: 700, letterSpacing: .3,
                       textTransform: 'uppercase', color: 'var(--text-dim)' }}>
            {title}
          </h2>
          <div style={{ display: 'flex', gap: 8 }}>{actions}</div>
        </header>
      )}
      <div style={{ padding: padded ? 14 : 0 }}>{children}</div>
    </section>
  );
}

/* ============================== Input ============================== */

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  invalid?: boolean;
  hint?: string;
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  function Input({ invalid, hint, style, ...rest }, ref) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0, flex: 1 }}>
        <input
          ref={ref}
          spellCheck={false}
          autoComplete="off"
          aria-invalid={invalid || undefined}
          style={{
            height: 38, padding: '0 12px',
            background: 'var(--bg)',
            color: 'var(--text)',
            border: `1px solid ${invalid ? 'var(--err)' : 'var(--border-strong)'}`,
            borderRadius: 'var(--radius-sm)',
            font: 'inherit',
            minWidth: 0, width: '100%',
            transition: `border-color var(--dur) var(--ease)`,
            ...style,
          }}
          {...rest}
        />
        {hint && (
          <span style={{ fontSize: 12, color: invalid ? 'var(--err)' : 'var(--text-faint)' }}>
            {hint}
          </span>
        )}
      </div>
    );
  }
);

/* ============================== Empty / Skeleton ============================== */

export function EmptyState({
  icon = '⤓', title, description, action,
}: {
  icon?: React.ReactNode; title: string; description?: string; action?: React.ReactNode;
}) {
  return (
    <div style={{
      display: 'flex', flexDirection: 'column', alignItems: 'center',
      gap: 8, padding: '44px 20px', textAlign: 'center',
    }}>
      <div aria-hidden style={{
        width: 46, height: 46, borderRadius: 14, display: 'grid', placeItems: 'center',
        background: 'var(--bg-elev-2)', border: '1px solid var(--border)',
        fontSize: 20, color: 'var(--text-faint)',
      }}>{icon}</div>
      <div style={{ fontWeight: 600 }}>{title}</div>
      {description && (
        <div style={{ color: 'var(--text-faint)', maxWidth: 380, fontSize: 13 }}>
          {description}
        </div>
      )}
      {action && <div style={{ marginTop: 6 }}>{action}</div>}
    </div>
  );
}

export function Skeleton({ height = 14, width = '100%', radius = 6 }: {
  height?: number | string; width?: number | string; radius?: number;
}) {
  return (
    <div
      aria-hidden
      style={{
        height, width, borderRadius: radius,
        background: 'linear-gradient(90deg, var(--bg-elev-2) 25%, var(--bg-hover) 37%, var(--bg-elev-2) 63%)',
        backgroundSize: '200% 100%',
        animation: 'gt-shimmer 1.3s ease-in-out infinite',
      }}
    />
  );
}

/* ============================== Progress ============================== */

export interface ProgressProps {
  /** 0–100. null/undefined + indeterminate=true renders a moving bar. */
  value?: number | null;
  indeterminate?: boolean;
  tone?: 'accent' | 'ok' | 'warn' | 'err';
  height?: number;
  label?: string;
}

const TONE: Record<NonNullable<ProgressProps['tone']>, string> = {
  accent: 'var(--accent)', ok: 'var(--ok)', warn: 'var(--warn)', err: 'var(--err)',
};

export function Progress({
  value, indeterminate = false, tone = 'accent', height = 6, label,
}: ProgressProps) {
  const pct = clampPercent(value);
  const isIndeterminate = indeterminate || pct === null;
  const color = TONE[tone];

  return (
    <div
      role="progressbar"
      aria-label={label ?? 'Download progress'}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={isIndeterminate ? undefined : Math.round(pct!)}
      aria-valuetext={isIndeterminate ? 'Working…' : `${Math.round(pct!)}%`}
      style={{
        position: 'relative', width: '100%', height,
        background: 'var(--bg-elev-2)',
        borderRadius: 99, overflow: 'hidden',
        boxShadow: 'inset 0 0 0 1px var(--border)',
      }}
    >
      {isIndeterminate ? (
        <div
          style={{
            position: 'absolute', inset: 0, width: '25%',
            background: `linear-gradient(90deg, transparent, ${color}, transparent)`,
            animation: 'gt-indeterminate 1.25s var(--ease) infinite',
          }}
        />
      ) : (
        <div
          style={{
            height: '100%',
            width: `${pct}%`,
            background: color,
            borderRadius: 99,
            transition: 'width 220ms linear',
          }}
        />
      )}
    </div>
  );
}

/* ============================== SkeletonCards ============================== */

export function SkeletonCards({ n = 3 }: { n?: number }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-label="Loading results">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="card overflow-hidden">
          <div className="skeleton aspect-video !rounded-none" />
          <div className="space-y-2 p-3">
            <div className="skeleton h-4 w-3/4" />
            <div className="skeleton h-3 w-1/2" />
          </div>
        </div>
      ))}
    </div>
  );
}

/* ============================== EmptyState / EmptyQueue ============================== */

export { EmptyState as EmptyQueue } from './ui';

/* ============================== Connection pill ============================== */

export type ConnState = 'connecting' | 'open' | 'reconnecting' | 'offline';

export function ConnectionPill({ state, transport }: { state: ConnState; transport?: string }) {
  const map: Record<ConnState, [string, 'ok'|'warn'|'err'|'neutral', string]> = {
    connecting:   ['Connecting…',   'neutral', 'Opening live progress channel'],
    open:         ['Live',          'ok',      `Connected${transport ? ` via ${transport}` : ''}`],
    reconnecting: ['Reconnecting…', 'warn',    'Lost connection, retrying automatically'],
    offline:      ['Offline',       'err',     'No live updates — is the backend running?'],
  };
  const [label, tone, title] = map[state];
  return (
    <Badge tone={tone} title={title}>
      <span aria-hidden style={{
        width: 7, height: 7, borderRadius: 99, background: 'currentColor',
        opacity: state === 'open' ? 1 : .7,
      }} />
      {label}
    </Badge>
  );
}
