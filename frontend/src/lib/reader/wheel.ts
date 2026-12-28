// #386: in page mode the mouse wheel turns pages. A trackpad sends dozens of small events
// per swipe, so deltas add up to one turn per gesture; a pause starts a new gesture.

export interface WheelLike {
	deltaX: number;
	deltaY: number;
	deltaMode: number;
	ctrlKey: boolean;
	preventDefault(): void;
}

export const WHEEL_THRESHOLD = 40;
export const WHEEL_GESTURE_GAP_MS = 250;
const LINE_PX = 30;

/**
 * Returns a wheel handler. `turn(1)` is forward in reading order, `turn(-1)` back.
 * `enabled()` is false in scroll mode, where the wheel keeps scrolling. `now` is a
 * shared clock: events from the book's own frame carry timestamps from another origin.
 */
export function wheelTurner(
	turn: (direction: 1 | -1) => void,
	enabled: () => boolean,
	now: () => number = () => performance.now()
) {
	let sum = 0;
	let last = -Infinity;
	let turned = false;
	return (e: WheelLike) => {
		if (!enabled() || e.ctrlKey) return; // ctrl+wheel is the browser's zoom
		const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
		if (!delta) return;
		e.preventDefault();
		const t = now();
		if (t - last > WHEEL_GESTURE_GAP_MS) {
			sum = 0;
			turned = false;
		}
		last = t;
		if (turned) return;
		sum += e.deltaMode === 1 ? delta * LINE_PX : delta;
		if (Math.abs(sum) < WHEEL_THRESHOLD) return;
		turned = true;
		turn(sum > 0 ? 1 : -1);
	};
}
