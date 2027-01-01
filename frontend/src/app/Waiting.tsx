import { dress, type Settings } from './settings';

/** The page before the first numbers. The server's own words, once it has said something. */
export function Waiting({ look, problem }: { look: Settings; problem: string | null }) {
  dress(look);
  return <p className="waiting" role="status">{problem ?? 'Waiting for the first numbers from TWS.'}</p>;
}
