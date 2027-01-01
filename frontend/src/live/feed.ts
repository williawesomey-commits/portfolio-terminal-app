import type { Source } from '../data/source';
import { Candles, type Ask, type Sent } from './candles';
import { kept, paused, sourceFrom, type Snapshot } from './source';

/** The server says something at least every ten seconds. */
const QUIET = 20_000;
const AGAIN = 3_000;
/** What a browser's connection is once it has given up, as it does after any answer that isn't a stream. */
const CLOSED = 2;
const SILENT = 'The app\'s server isn\'t answering.';

type Timer = ReturnType<typeof setTimeout>;

/** The connection to the server. It gives a new source for every snapshot, and lasts through a server that comes and goes. */
export class Feed {
  private stream: EventSource | undefined;
  private last: Snapshot | null = null;
  /** Why the last snapshot can't be called live, or why there is none. */
  private problem: string | null = null;
  private quiet: Timer | undefined;
  private again: Timer | undefined;
  private readonly sources: ((s: Source) => void)[] = [];
  private readonly problems: ((problem: string | null) => void)[] = [];

  private readonly candles: Candles;

  constructor(private readonly open: (url: string) => EventSource = (url) => new EventSource(url), ask: Ask = (url, init) => fetch(url, init)) {
    this.candles = new Candles(ask, () => this.give());
    this.connect();
    this.wait();
  }

  onSource(tell: (s: Source) => void): void { this.sources.push(tell); }
  /** Why there are no numbers yet. After the first snapshot, a source says so itself. */
  onProblem(tell: (problem: string | null) => void): void { this.problems.push(tell); }

  close(): void {
    clearTimeout(this.quiet);
    clearTimeout(this.again);
    this.stream?.close();
    this.candles.close();
  }

  /** In place of the one before, so there is never more than one. */
  private connect(): void {
    clearTimeout(this.again);
    this.stream?.close();
    const stream = this.stream = this.open(`/api/stream?page=${this.candles.page}`);
    stream.addEventListener('snapshot', (e: MessageEvent<string>) => { this.last = kept(this.last, JSON.parse(e.data) as Snapshot); this.heard(null, true); });
    // With no snapshot of its own to send, the server says why.
    stream.addEventListener('here', (e: MessageEvent<string>) => this.heard((JSON.parse(e.data) as { problem?: string | null }).problem ?? null));
    stream.addEventListener('bars', (e: MessageEvent<string>) => { this.wait(); this.candles.heard(JSON.parse(e.data) as Sent); });
    stream.addEventListener('open', () => this.candles.again());
    // A connection that only broke is taken up again by the browser itself.
    stream.addEventListener('error', () => {
      if (stream.readyState !== CLOSED) return;
      clearTimeout(this.again);
      this.again = setTimeout(() => this.connect(), AGAIN);
    });
  }

  private wait(): void {
    clearTimeout(this.quiet);
    this.quiet = setTimeout(() => {
      // A proxy can hold the page's side open after the server is gone, and then no error ever comes.
      this.connect();
      this.wait();
      // Last, because whoever listens can fail, and that mustn't end the trying.
      this.say(SILENT);
    }, QUIET);
  }

  private heard(problem: string | null, isNew = false): void {
    this.wait();
    this.say(problem, isNew);
  }

  private say(problem: string | null, isNew = false): void {
    if (problem === this.problem && !isNew) return;
    this.problem = problem;
    if (!this.last) return this.problems.forEach((tell) => tell(problem));
    this.give();
  }

  /** The numbers and the candles there are now, as a new source. */
  private give(): void {
    if (!this.last) return;
    const source = sourceFrom(this.problem ? paused(this.last, this.problem) : this.last, this.candles);
    this.candles.given();
    this.sources.forEach((tell) => tell(source));
  }
}
