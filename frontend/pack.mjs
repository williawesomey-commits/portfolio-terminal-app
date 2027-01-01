// Packs the app into one file that opens by itself, with its made-up data: npm run pack
import { writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { build } from 'vite';

/** The demo page, which is also the look the browser checks compare with. */
export const KEPT = new URL('../docs/index.html', import.meta.url);

/** `from` is the made-up app, or src/main.tsx for the one that asks the server. */
export async function pack(from = 'src/packed.tsx') {
  // The browser check runs this too, and would otherwise pack React's slower version for testing.
  process.env.NODE_ENV = 'production';
  const { output } = await build({
    configFile: false, root: fileURLToPath(new URL('.', import.meta.url)), logLevel: 'warn', mode: 'production',
    build: { write: false, assetsInlineLimit: 1e9, cssCodeSplit: false, modulePreload: false, rolldownOptions: { input: from, output: { format: 'iife' } } },
  });
  const js = output.find((f) => f.type === 'chunk').code.replaceAll('</script', '<\\/script');
  const css = output.filter((f) => f.fileName.endsWith('.css')).map((f) => f.source).join('\n');
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Portfolio terminal</title><style>${css}</style></head>
<body><div id="app"></div><script>${js}</script></body></html>
`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  // OUT packs somewhere else, to try something without touching the page that is kept.
  const out = process.env.OUT ?? fileURLToPath(KEPT);
  writeFileSync(out, await pack());
  console.log(out);
}
