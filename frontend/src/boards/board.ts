import type { Name } from '../data/shapes';

export const TABS = ['Portfolio', 'Markets'] as const;
export type Tab = (typeof TABS)[number];
/** Widgets with the same letter follow the same name. */
export type Group = 'A' | 'B' | 'C' | 'D';
/** The group that follows a number about the economy. No ticker can be picked in it, and no price chart can follow it. */
export const NUMBERS: Group = 'C';

/** One widget on a board: where it sits, what it follows, and what you chose in it. */
export interface Place {
  id: string;
  widget: string;
  /** Its place, on a board 24 across and 24 down. Any fraction will do. */
  x: number;
  y: number;
  w: number;
  h: number;
  /** Null when it follows nothing. Then it stays on `name`. */
  group: Group | null;
  name?: Name;
  choice: Record<string, string>;
}

export interface Board {
  id: string;
  tab: Tab;
  name: string;
  places: Place[];
}
