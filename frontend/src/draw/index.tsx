import type { Shape } from '../data/shapes';
import { Falls, Losses } from './Falls';
import { Note } from './Note';
import { Pair } from './Pair';
import type { DrawProps } from './props';
import { Table } from './Table';
import { Tiles } from './Tiles';
import { Lines, Price } from './Time';

/** The eight ways anything is drawn. A new kind of drawing is added here, and nowhere else. */
export function Draw(props: DrawProps<Shape>) {
  const { shape } = props;
  switch (shape.kind) {
    case 'table': return <Table {...props} shape={shape} />;
    case 'price': return <Price {...props} shape={shape} />;
    case 'lines': return <Lines {...props} shape={shape} />;
    case 'pair': return <Pair {...props} shape={shape} />;
    case 'tiles': return <Tiles {...props} shape={shape} />;
    case 'note': return <Note {...props} shape={shape} />;
    case 'falls': return <Falls {...props} shape={shape} />;
    case 'losses': return <Losses {...props} shape={shape} />;
  }
}

export type { DrawProps } from './props';
