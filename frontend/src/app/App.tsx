import { useEffect, useMemo } from 'react';
import type { Source } from '../data/source';
import { BoardBar, Over, TopBar } from './Bars';
import { Board } from './Board';
import { dress } from './settings';
import { adjust, get, say, set, show, showAccount, undoLast, useStore } from './store';
import { SourceContext } from './ui';

function Toast() {
  const toast = useStore((s) => s.toast);
  return toast && <div className="toast" role="status">{toast.text}{toast.undo && <button onClick={() => { const { undo } = toast; set({ toast: null }); undo!(); }}>Undo</button>}</div>;
}

export function App({ source: whole }: { source: Source }) {
  const settings = useStore((s) => s.settings);
  const account = useStore((s) => s.account);
  // Everything on the page takes its figures from here, so it all shows the same account.
  const source = useMemo(() => ({ ...(whole.accounts?.of(account) ?? whole), withDividends: settings.dividends }), [whole, account, settings.dividends]);
  // The first snapshot after a reload can come without the accounts, so what is picked may be in another one.
  const shown = source.accounts?.shown;
  useEffect(() => { if (shown) showAccount(whole, shown); }, [shown]);
  const { hide } = settings;
  const dark = settings.theme === 'Dark';
  // Before anything is drawn, because the charts read their colours and their face from the page.
  dress(settings);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const s = get();
      const command = e.metaKey || e.ctrlKey;
      if (command && e.key === 'k') { e.preventDefault(); return set({ search: { place: null } }); }
      if (command && !e.shiftKey && e.key === 'z' && !(e.target as HTMLElement).closest?.('input, textarea')) { e.preventDefault(); if (!undoLast()) say('Nothing to undo'); return; }
      if (s.search || command || e.altKey || (e.target as HTMLElement).closest?.('input, select, textarea, dialog')) return;
      if (e.key === 'Escape') return set(s.full ? { full: null } : { library: false });
      const b = /^[1-9]$/.test(e.key) && s.boards.filter((x) => x.tab === s.tab)[Number(e.key) - 1];
      if (b) return show(b);
      if (e.key === 'H' && e.shiftKey) { e.preventDefault(); return adjust({ hide: !s.settings.hide }); }
      // Typing a letter starts a search, as it does on a trading screen.
      if (/^[a-z]$/i.test(e.key)) { e.preventDefault(); set({ search: { place: null, typed: e.key.toUpperCase() } }); }
    };
    addEventListener('keydown', key);
    // The browser remembers its zoom from the first mock-up, and this page is already at the size that zoom gave.
    if (Math.abs(devicePixelRatio - Math.round(devicePixelRatio)) > 0.01) say('Your browser is zoomed. Press ⌘0 to see the true size');
    return () => removeEventListener('keydown', key);
  }, []);
  return (
    <SourceContext value={source}>
      <div className="app"><TopBar dark={dark} /><BoardBar /><Board look={`${dark} ${hide}`} /></div>
      <Over /><Toast />
    </SourceContext>
  );
}
