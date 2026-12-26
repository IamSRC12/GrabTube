// frontend/src/components/PathDialog.tsx
import React, { useEffect, useRef, useState } from 'react';
import { Button, Input } from './ui';

export function PathDialog({
  initial, onCancel, onConfirm,
}: { initial?: string; onCancel: () => void; onConfirm: (path: string) => void }) {
  const [value, setValue] = useState(initial ?? '');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onCancel]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Choose download folder"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onCancel(); }}
      style={{
        position: 'fixed', inset: 0, zIndex: 9000,
        background: 'rgba(4,6,10,.6)', backdropFilter: 'blur(2px)',
        display: 'grid', placeItems: 'center', padding: 20,
      }}
    >
      <form
        onSubmit={(e) => { e.preventDefault(); onConfirm(value); }}
        style={{
          width: 'min(560px, 100%)', background: 'var(--bg-elev)',
          border: '1px solid var(--border)', borderRadius: 'var(--radius-lg)',
          boxShadow: 'var(--shadow-2)', padding: 18,
          display: 'flex', flexDirection: 'column', gap: 12,
        }}
      >
        <h2 style={{ margin: 0, fontSize: 16 }}>Download folder</h2>
        <p style={{ margin: 0, color: 'var(--text-faint)', fontSize: 13 }}>
          Paste a full path. The folder must exist and be writable.
        </p>
        <Input
          ref={inputRef}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="C:\\Users\\you\\Videos\\GrabTube"
          hint="Tip: copy the path from File Explorer's address bar."
        />
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
          <Button type="submit" variant="primary">Use this folder</Button>
        </div>
      </form>
    </div>
  );
}

