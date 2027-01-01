import type { Name, Shape } from '../data/shapes';

/** What every drawing is given. It gets data and says what was pointed at, and knows nothing else about the app. */
export interface DrawProps<S extends Shape> {
  shape: S;
  /** The widget's own id, for linking charts to each other. */
  id: string;
  /** The space it has, in pixels. */
  size: { w: number; h: number };
  /** The size of body text, in pixels. Every length is a multiple of it. */
  rem: number;
  /** Changes when the colours do, so that charts read them again. */
  look: string;
  /** Amounts of your own money are left out. */
  hide: boolean;
  /** The day the data is from, for putting dates in order. */
  today: string;
  picked: (name: Name | undefined) => boolean;
  pick: (name: Name) => void;
  /** What the pointer is over, written out for the title bar. Null when it leaves. */
  read: (text: string | null) => void;
  /** Kept with the widget, such as which column it is sorted by. */
  kept: Record<string, string>;
  keep: (key: string, value: string) => void;
  /** Filled in by a chart that lines can be drawn on. */
  pen: { current: (() => void) | null };
  /** Told when a line has been placed, or given up. */
  placed: () => void;
}
