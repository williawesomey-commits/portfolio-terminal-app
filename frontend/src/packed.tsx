import './app/app.css';
import { createRoot } from 'react-dom/client';
import { App } from './app/App';
import { sample } from './sample';

// The app on made-up numbers, for npm run pack. main.tsx is the one on your real account.
const source = sample;

createRoot(document.getElementById('app')!).render(<App source={source} />);
