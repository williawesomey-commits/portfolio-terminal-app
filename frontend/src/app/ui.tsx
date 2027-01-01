import { createContext, useCallback, useContext, useRef, useState } from 'react';
import { equal } from '../data/change';
import type { Source } from '../data/source';

/** Where every number comes from. Only ../main.tsx and ../packed.tsx say which source that is. */
export const SourceContext = createContext<Source | null>(null);
export const useSource = (): Source => useContext(SourceContext)!;

/** Runs something that may fail on odd data, so that one failure never takes the page with it. */
export function attempt<T>(make: () => T): T | null {
  try { return make(); } catch (error) { console.error(error); return null; }
}

/** The value as it was, for as long as the new one says the same. So a price that doesn't touch a widget doesn't make it draw. */
export function useSettled<T>(value: T): T {
  const kept = useRef(value);
  if (!equal(kept.current, value)) kept.current = value;
  return kept.current;
}

export interface Size { w: number; h: number }
export function useSize<T extends HTMLElement>(): [(el: T | null) => void, Size] {
  const [size, setSize] = useState<Size>({ w: 0, h: 0 });
  const watcher = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: T | null) => {
    watcher.current?.disconnect();
    if (!el) return;
    const measure = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    watcher.current = new ResizeObserver(measure);
    watcher.current.observe(el);
  }, []);
  return [ref, size];
}

const PATHS = { plus: 'M8 3v10M3 8h10', more: 'M3 8h.01M8 8h.01M13 8h.01', down: 'M4.5 6.5 8 10l3.5-3.5', line: 'M3.5 12.5l9-9M3.5 12.5h.01M12.5 3.5h.01' } as const;
/** The small signs in a widget's title bar. */
export const Icon = ({ name }: { name: keyof typeof PATHS }) => <svg className="icon" viewBox="0 0 16 16" aria-hidden="true"><path d={PATHS[name]} /></svg>;
