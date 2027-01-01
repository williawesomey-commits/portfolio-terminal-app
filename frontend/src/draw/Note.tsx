import type { Note as Shape } from '../data/shapes';
import type { DrawProps } from './props';

/** Your own words, and the facts that test them. */
export function Note({ shape }: DrawProps<Shape>) {
  return (
    <div className="scroller note" tabIndex={0}>
      <p className="words">{shape.words ?? (shape.state.text === 'Not held' ? 'You don\'t hold this.' : 'No reason written yet.')}</p>
      <table className="table bare"><tbody>
        <tr><td className="left grows">State</td><td><span className={`state ${shape.state.level}`}>{shape.state.text}</span></td></tr>
        {shape.facts.map((f) => <tr key={f.label}><td className="left grows">{f.label}</td><td className={f.level === 'bad' ? 'down' : f.level === 'warn' ? 'warn' : ''}>{f.value}</td></tr>)}
      </tbody></table>
    </div>
  );
}
