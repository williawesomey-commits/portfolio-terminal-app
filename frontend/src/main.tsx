import './app/app.css';
import { createRoot } from 'react-dom/client';
import { App } from './app/App';
import { savedSettings, startWith } from './app/store';
import { Waiting } from './app/Waiting';
import { Feed } from './live/feed';

// The app on your real account, from the server on this Mac. packed.tsx is the same app on made-up numbers.

/** Its boards are kept apart from the sample's. */
const KEY = 'terminal-live-1';

const root = createRoot(document.getElementById('app')!);
const look = savedSettings(KEY);
const wait = (problem: string | null) => root.render(<Waiting look={look} problem={problem} />);
wait(null);

const feed = new Feed();
feed.onProblem(wait);
let isStarted = false;
feed.onSource((source) => {
  // The boards start on what you hold, so they wait for the first numbers.
  if (!isStarted) startWith(KEY, source);
  isStarted = true;
  root.render(<App source={source} />);
});
