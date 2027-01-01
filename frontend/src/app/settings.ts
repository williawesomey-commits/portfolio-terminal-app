/** What you can adjust, in the main menu. */
export interface Settings {
  /** 1 is the size you chose: two thirds of the first mock-up, or four presses of ⌘−. */
  size: number;
  theme: 'Light' | 'Dark';
  /** Leaves out amounts of your own money. */
  hide: boolean;
  /** Ratios and changes over a period count dividends in. */
  dividends: boolean;
}

export const FIRST: Settings = { size: 1, theme: 'Light', hide: false, dividends: true };
export const SIZES = [0.9, 1, 1.1, 1.2, 1.35, 1.5] as const;
/** The space between widgets, in pixels. */
export const GAP = 3;

/** Body text at the first size, in pixels. Every length on the page is a multiple of it, charts included. */
export const BODY = 28 / 3;
export const rem = (s: Settings): number => BODY * s.size;

/** A saved setting that this version doesn't have goes back to the first one. */
export const mendSettings = (saved: Partial<Settings> | undefined): Settings => ({
  size: SIZES.includes(saved?.size as never) ? saved!.size! : FIRST.size,
  theme: saved?.theme === 'Dark' ? 'Dark' : FIRST.theme,
  hide: saved?.hide === true,
  dividends: saved?.dividends !== false,
});

/** Puts the look you chose on the page. */
export function dress({ size, theme }: Settings): void {
  const root = document.documentElement;
  root.dataset.theme = theme === 'Dark' ? 'dark' : 'light';
  root.style.setProperty('--size', String(size));
  root.style.setProperty('--gap', `${GAP}px`);
}
