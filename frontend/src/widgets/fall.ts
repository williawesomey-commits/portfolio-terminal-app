import { basis, less, unshocked, widget } from './widget';

const NOTHING = 'Nothing works this out yet';

export default widget({
  title: 'If markets fall',
  category: 'Portfolio & risk',
  about: 'Account change against a Nasdaq-100 move',
  size: { w: 12, h: 9 },
  least: { w: 5, h: 4 },
  data({ source }) {
    const s = source.shocks();
    const whole = ({ move, changes }: { move: number; changes: Record<string, number> }) => ({ move, change: Object.values(changes).reduce((a, b) => a + b, 0) });
    return { kind: 'falls', basis: { ...basis(source, s?.rule ?? NOTHING), lacks: less(unshocked(source).map((p) => p.name)) }, market: s?.market ?? '', worth: source.account().value, curve: s?.steps.map(whole) ?? [], gone: s?.gone ? whole(s.gone) : null };
  },
});
