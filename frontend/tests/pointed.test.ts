import { describe, expect, it } from 'vitest';
import { pointed } from '../src/draw/dress';

describe('the marks beside the axes', () => {
  it('show only while the pointer is on that chart, so linked charts stay quiet', () => {
    const asked: boolean[] = [];
    const element = new EventTarget() as HTMLElement;
    const stop = pointed(element, (on) => asked.push(on));
    element.dispatchEvent(new Event('pointerleave'));
    expect(asked, 'a chart nobody points at is never touched').toEqual([]);
    for (const type of ['pointermove', 'pointermove', 'pointerleave', 'pointermove']) element.dispatchEvent(new Event(type));
    expect(asked, 'and it is only told when that changes').toEqual([true, false, true]);
    stop();
    element.dispatchEvent(new Event('pointerleave'));
    expect(asked).toEqual([true, false, true]);
  });
});
