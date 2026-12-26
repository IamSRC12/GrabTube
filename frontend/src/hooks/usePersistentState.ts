// frontend/src/hooks/usePersistentState.ts
import { useCallback, useEffect, useRef, useState } from 'react';

export function usePersistentState<T>(
  key: string,
  initial: T,
  validate?: (v: unknown) => boolean
): [T, (v: T | ((prev: T) => T)) => void] {
  const storageKey = `grabtube.${key}`;
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(storageKey);
      if (raw === null) return initial;
      const parsed = JSON.parse(raw) as T;
      if (validate && !validate(parsed)) return initial;
      return parsed;
    } catch {
      return initial;
    }
  });

  const writeTimer = useRef<number | null>(null);
  useEffect(() => {
    if (writeTimer.current) window.clearTimeout(writeTimer.current);
    writeTimer.current = window.setTimeout(() => {
      try { window.localStorage.setItem(storageKey, JSON.stringify(value)); } catch { /* quota */ }
    }, 200);
    return () => { if (writeTimer.current) window.clearTimeout(writeTimer.current); };
  }, [storageKey, value]);

  const set = useCallback((v: T | ((prev: T) => T)) => setValue(v), []);
  return [value, set];
}
