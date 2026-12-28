import { describe, expect, it } from 'vitest';
import { WHEEL_GESTURE_GAP_MS, wheelTurner, type WheelLike } from './wheel';

function setup(paged = true) {
	let t = 0;
	const turns: number[] = [];
	let prevented = 0;
	const handle = wheelTurner((d) => turns.push(d), () => paged, () => t);
	const wheel = (dy: number, opts: Partial<WheelLike> & { at?: number } = {}) => {
		if (opts.at !== undefined) t = opts.at;
		handle({ deltaX: 0, deltaY: dy, deltaMode: 0, ctrlKey: false, ...opts, preventDefault: () => prevented++ });
	};
	return { wheel, turns, prevented: () => prevented, tick: (ms: number) => (t += ms) };
}

describe('wheel page turns (#386)', () => {
	it('turns once per mouse notch, forward and back', () => {
		const s = setup();
		s.wheel(100, { at: 0 });
		s.wheel(-100, { at: 1000 });
		expect(s.turns).toEqual([1, -1]);
	});

	it('a trackpad swipe of many small deltas turns one page', () => {
		const s = setup();
		for (let i = 0; i < 40; i++) s.wheel(8, { at: i * 16 });
		expect(s.turns).toEqual([1]);
		s.wheel(8, { at: 40 * 16 + WHEEL_GESTURE_GAP_MS + 1 });
		for (let i = 0; i < 5; i++) s.wheel(8, { at: 40 * 16 + WHEEL_GESTURE_GAP_MS + 10 + i * 16 });
		expect(s.turns).toEqual([1, 1]); // a new gesture after the pause
	});

	it('small nudges below the threshold do nothing', () => {
		const s = setup();
		s.wheel(10, { at: 0 });
		s.wheel(10, { at: 10 });
		expect(s.turns).toEqual([]);
	});

	it('line-mode wheels (Firefox) count lines as pixels', () => {
		const s = setup();
		s.wheel(3, { at: 0, deltaMode: 1 });
		expect(s.turns).toEqual([1]);
	});

	it('horizontal swipes turn too', () => {
		const s = setup();
		s.wheel(0, { at: 0, deltaX: -80 });
		expect(s.turns).toEqual([-1]);
	});

	it('leaves scroll mode and ctrl+wheel zoom alone', () => {
		const scroll = setup(false);
		scroll.wheel(100, { at: 0 });
		expect(scroll.turns).toEqual([]);
		expect(scroll.prevented()).toBe(0);
		const zoom = setup();
		zoom.wheel(100, { at: 0, ctrlKey: true });
		expect(zoom.turns).toEqual([]);
		expect(zoom.prevented()).toBe(0);
	});
});
