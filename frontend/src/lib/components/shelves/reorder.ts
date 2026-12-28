/** Pure helpers for reordering a list (drag-and-drop and keyboard). */

/** Return a copy of `items` with the item at `from` moved so it ends up at index `to`. */
export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
	const next = [...items];
	if (from < 0 || from >= next.length) return next;
	const target = Math.max(0, Math.min(next.length - 1, to));
	if (target === from) return next;
	const [item] = next.splice(from, 1);
	next.splice(target, 0, item);
	return next;
}

/**
 * Insertion gap (0..n) for a pointer at `y`, given each row's vertical midpoint
 * in list order: the number of rows whose midpoint lies above the pointer.
 */
export function gapAt(midpoints: readonly number[], y: number): number {
	let gap = 0;
	for (const m of midpoints) if (y > m) gap++;
	return gap;
}

/** Final index of an item dragged from `from` and dropped into insertion gap `gap`. */
export function gapToIndex(from: number, gap: number): number {
	return gap > from ? gap - 1 : gap;
}

/** True when dropping `from` into `gap` would leave the order unchanged. */
export function isNoopGap(from: number, gap: number): boolean {
	return gap === from || gap === from + 1;
}

/**
 * Auto-scroll step in px per frame for a pointer at `y` in a viewport of `height`:
 * negative near the top edge, positive near the bottom, 0 in between. Speed ramps
 * linearly from 0 at `edge` px from the edge to `max` at (or beyond) the edge.
 */
export function autoScrollStep(y: number, height: number, edge = 64, max = 16): number {
	if (height <= 0 || edge <= 0) return 0;
	const zone = Math.min(edge, height / 3);
	if (y < zone) return -Math.round(max * Math.min(1, (zone - y) / zone));
	if (y > height - zone) return Math.round(max * Math.min(1, (y - (height - zone)) / zone));
	return 0;
}
