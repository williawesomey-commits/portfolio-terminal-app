import type { Widget } from './widget';

const files = import.meta.glob<{ default: Widget }>(['./*.ts', '!./index.ts', '!./widget.ts'], { eager: true });

/** Every widget in this folder, by its file's name. */
export const widgets: Record<string, Widget> = Object.fromEntries(Object.entries(files).map(([path, file]) => [path.slice(2, -3), file.default]));

export * from './widget';
