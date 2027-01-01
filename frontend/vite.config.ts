import { defineConfig } from 'vitest/config';

export default defineConfig({
  build: { rolldownOptions: { input: ['index.html', 'trial.html', 'moving.html'] } },
  // The numbers come from the server, python -m app.server. It is told which address the page used, so that it can refuse a strange one.
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8620', changeOrigin: false } } },
  // A test reads the style sheet, to check that every colour in it can be read.
  test: { css: { include: /app\.css/ } },
});
