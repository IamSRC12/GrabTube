// frontend/src/components/QueueRow.tsx
import React from 'react';
import { Badge, IconButton, Progress } from './ui';
import { formatBytes, formatEta, formatSpeed, truncateMiddle } from '../lib/format';

export type JobStatus =
  | 'queued' | 'downloading' | 'processing' | 'paused' | 'done'
  | 'error' | 'retry' | 'cancelled';

export interface Job {
  id: string;
  url: string;
  title?: string | null;
  thumbnail?: string | null;
  kind?: string | null;
  quality?: string | null;
  videoOnly?: boolean;
  status: JobStatus;
  percent?: number | null;
  speed?: number | string | null;
  eta?: number | null;
  stage?: string | null;
  totalBytes?: number | null;
  downloadedBytes?: number | null;
  error?: string | null;
  savedPath?: string | null;
  outputPath?: string | null;
}

const STATUS_META: Record<JobStatus, {
  label: string; tone: 'neutral'|'accent'|'ok'|'warn'|'err';
  bar: 'accent'|'ok'|'warn'|'err'; showBar: boolean;
}> = {
  queued:      { label: 'Queued',     tone: 'neutral', bar: 'accent', showBar: false },
  downloading: { label: 'Downloading',tone: 'accent',  bar: 'accent', showBar: true  },
  processing:  { label: 'Processing', tone: 'warn',    bar: 'warn',   showBar: true  },
  paused:      { label: 'Paused',     tone: 'warn',    bar: 'warn',   showBar: true  },
  done:        { label: 'Done',       tone: 'ok',      bar: 'ok',     showBar: true  },
  error:       { label: 'Failed',     tone: 'err',     bar: 'err',    showBar: true  },
  retry:       { label: 'Retrying',   tone: 'warn',    bar: 'warn',   showBar: true  },
  cancelled:   { label: 'Cancelled',  tone: 'neutral', bar: 'accent', showBar: false },
};

export interface QueueRowProps {
  job: Job;
  onPause?: (id: string) => void;
  onResume?: (id: string) => void;
  onRetry?: (id: string) => void;
  onCancel?: (id: string) => void;
  onRemove?: (id: string) => void;
  onReveal?: (path: string) => void;
  onDownload?: (id: string) => void;
  onCopyUrl?: (url: string) => void;
}

function QueueRowImpl({
  job, onPause, onResume, onRetry, onCancel, onRemove, onReveal, onDownload, onCopyUrl,
}: QueueRowProps) {
  const meta = STATUS_META[job.status] ?? STATUS_META.queued;
  const displayTitle = job.title?.trim() || truncateMiddle(job.url, 72);

  // Unknown total size (live streams, some HLS) -> indeterminate instead of dead 0%.
  const indeterminate =
    (job.status === 'downloading' || job.status === 'processing') &&
    (job.percent === null || job.percent === undefined);

  const isActive = job.status === 'downloading' || job.status === 'processing' || job.status === 'retry';
  const isTerminal = job.status === 'done' || job.status === 'error' || job.status === 'cancelled';

  return (
    <li
      style={{
        display: 'grid',
        gridTemplateColumns: 'auto minmax(0, 1fr) auto',
        gap: 12,
        alignItems: 'center',
        padding: '10px 14px',
        borderBottom: '1px solid var(--border)',
        transition: 'background var(--dur) var(--ease)',
      }}
      onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--bg-hover)'; }}
      onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent'; }}
    >
      {/* thumbnail */}
      <div style={{
        width: 64, height: 36, borderRadius: 'var(--radius-sm)', flexShrink: 0,
        background: 'var(--bg-elev-2)', border: '1px solid var(--border)',
        overflow: 'hidden', display: 'grid', placeItems: 'center',
        color: 'var(--text-faint)', fontSize: 11,
      }}>
        {job.thumbnail ? (
          <img
            src={job.thumbnail}
            alt=""
            loading="lazy"
            onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = 'none'; }}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        ) : '▶'}
      </div>

      {/* body */}
      <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
          <span className="gt-truncate" title={job.title || job.url} style={{ fontWeight: 600 }}>
            {displayTitle}
          </span>
          <Badge tone={meta.tone} title={job.stage || undefined}>{meta.label}</Badge>
        </div>

        {meta.showBar && (
          <Progress
            value={job.status === 'done' ? 100 : job.percent}
            indeterminate={indeterminate}
            tone={meta.bar}
            label={`${displayTitle} — ${meta.label}`}
          />
        )}

        <div
          className="gt-tnum"
          style={{
            display: 'flex', gap: 14, flexWrap: 'wrap',
            fontSize: 12, color: 'var(--text-faint)', minHeight: 18,
          }}
        >
          {job.status === 'error' ? (
            <span style={{ color: 'var(--err)', wordBreak: 'break-word' }} data-selectable>
              {job.error || 'Unknown error'}
            </span>
          ) : (
            <>
              {typeof job.percent === 'number' && !indeterminate && (
                <span>{Math.round(job.percent)}%</span>
              )}
              {isActive && <span>{formatSpeed(job.speed)}</span>}
              {isActive && job.eta != null && <span>ETA {formatEta(job.eta)}</span>}
              {job.totalBytes != null && <span>{formatBytes(job.totalBytes)}</span>}
              {job.status === 'done' && job.outputPath && (
                <span className="gt-truncate" title={job.outputPath} style={{ maxWidth: 320 }}>
                  {truncateMiddle(job.outputPath, 56)}
                </span>
              )}
              {job.stage && job.status !== 'done' && <span>{job.stage}</span>}
            </>
          )}
        </div>
      </div>

      {/* actions */}
      <div style={{ display: 'flex', gap: 4, flexShrink: 0 }}>
        {job.status === 'done' && onDownload && (
          <IconButton label="Download file" onClick={() => onDownload(job.id)}>⤓</IconButton>
        )}
        {job.status === 'done' && (job.savedPath || job.outputPath) && onReveal && (
          <IconButton label="Show in folder" onClick={() => onReveal((job.savedPath || job.outputPath)!)}>📂</IconButton>
        )}
        {(isActive || job.status === 'queued') && onPause && (
          <IconButton label="Pause download" onClick={() => onPause(job.id)}>⏸</IconButton>
        )}
        {job.status === 'paused' && onResume && (
          <IconButton label="Resume download" onClick={() => onResume(job.id)}>▶</IconButton>
        )}
        {(job.status === 'error' || job.status === 'cancelled') && onRetry && (
          <IconButton label="Retry download" onClick={() => onRetry(job.id)}>↻</IconButton>
        )}
        {onCopyUrl && (
          <IconButton label="Copy source URL" onClick={() => onCopyUrl(job.url)}>⧉</IconButton>
        )}
        {(isActive || job.status === 'queued' || job.status === 'paused') && onCancel && (
          <IconButton label="Cancel download" variant="danger" onClick={() => onCancel(job.id)}>■</IconButton>
        )}
        {isTerminal && onRemove && (
          <IconButton label="Remove from list" onClick={() => onRemove(job.id)}>×</IconButton>
        )}
      </div>
    </li>
  );
}

/* Progress events fire many times per second — memo keeps the list cheap. */
export const QueueRow = React.memo(QueueRowImpl, (a, b) => {
  const x = a.job, y = b.job;
  return (
    x.id === y.id && x.status === y.status && x.percent === y.percent &&
    x.speed === y.speed && x.eta === y.eta && x.stage === y.stage &&
    x.title === y.title && x.error === y.error && x.quality === y.quality &&
    x.savedPath === y.savedPath && x.outputPath === y.outputPath &&
    x.thumbnail === y.thumbnail && x.totalBytes === y.totalBytes
  );
});
