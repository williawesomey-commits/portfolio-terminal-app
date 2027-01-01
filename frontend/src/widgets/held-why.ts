import { basis, widget } from './widget';

/** It says so in its title bar, like any list with a price missing. */
export default widget({
  title: 'What explains today',
  category: 'Portfolio & risk',
  about: 'Not built yet',
  held: true,
  size: { w: 8, h: 6 },
  least: { w: 4, h: 3 },
  data: ({ source }) => ({ kind: 'table', columns: [], rows: [], empty: '', basis: { ...basis(source, 'Nothing works this out yet'), lacks: 'No data' } }),
});
