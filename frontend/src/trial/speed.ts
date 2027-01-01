/** 30 frames a second is 33.33 ms each. The rest allows for browsers that count in whole milliseconds. */
export const LIMIT_MS = 34;

export interface FrameStats {
  frames: number;
  p50: number;
  p95: number;
  pass: boolean;
}

/** Milliseconds between frames: the middle one, and the one that 95% are at or under. */
export function frameStats(intervalsMs: number[]): FrameStats {
  const sorted = [...intervalsMs].sort((a, b) => a - b);
  const rank = (percent: number) => sorted[Math.ceil((percent * sorted.length) / 100) - 1] ?? NaN;
  const p95 = rank(95);
  return { frames: sorted.length, p50: rank(50), p95, pass: p95 <= LIMIT_MS };
}

/** Where the test looks after so many seconds: it pans while it zooms from 120 bars to all of them. */
export function viewAt(seconds: number, bars: number): { from: number; to: number } {
  const wave = (period: number) => (1 - Math.cos((2 * Math.PI * seconds) / period)) / 2;
  const count = 120 * (bars / 120) ** wave(8);
  const to = bars - 1 - wave(5) * (bars - count);
  return { from: Math.max(0, to - count + 1), to };
}

/** Call `onFrame` every frame and time the gaps. Stops early when the page is hidden. */
export function measureFrames(
  seconds: number,
  onFrame: (elapsedSeconds: number) => void,
): Promise<{ intervals: number[]; complete: boolean }> {
  return new Promise((resolve) => {
    const intervals: number[] = [];
    let start: number | null = null;
    let previous = 0;
    let request = 0;
    const finish = (complete: boolean) => {
      cancelAnimationFrame(request);
      clearTimeout(timeout);
      document.removeEventListener('visibilitychange', onHidden);
      resolve({ intervals, complete });
    };
    const onHidden = () => {
      if (document.hidden) finish(false);
    };
    const step = (now: number) => {
      if (start === null) start = now;
      else intervals.push(now - previous);
      previous = now;
      const elapsed = (now - start) / 1000;
      if (elapsed >= seconds) {
        finish(true);
        return;
      }
      onFrame(elapsed);
      request = requestAnimationFrame(step);
    };
    // A covered window gets no frames at all, and must not leave the test waiting for ever.
    const timeout = setTimeout(() => finish(false), (seconds + 5) * 1000);
    document.addEventListener('visibilitychange', onHidden);
    request = requestAnimationFrame(step);
  });
}
