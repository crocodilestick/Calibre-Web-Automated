import { describe, expect, it } from 'vitest';
import { GAP, IDLE, ReadingTime } from './reading-time';

const S = 1000;
function run(t: ReadingTime, from: number, seconds: number, on = true) {
	let now = from;
	for (; now < from + seconds * S;) t.step((now += 5 * S), on);
	return now;
}

describe('ReadingTime', () => {
	let n = 0;
	const key = () => `k${++n}`;

	it('counts while something happens and stops when nothing does', () => {
		const t = new ReadingTime(key, 0);
		let now = run(t, 0, 120);
		t.touch(now);
		expect(t.sitting(now).seconds).toBe(120);
		now = run(t, now, 20 * 60);
		expect(t.sitting(now)).toMatchObject({ seconds: 120 + IDLE / S, elapsed: 120 + 20 * 60 });
	});

	it('leaves out hidden time and a sleeping computer', () => {
		const t = new ReadingTime(key, 0);
		let now = run(t, 0, 60);
		now = run(t, now, 60, false);
		now += 10 * 60 * S;
		t.step(now, true);
		expect(t.sitting(now).seconds).toBe(60);
	});

	it('starts a new sitting after a long pause, not after a short one', () => {
		const t = new ReadingTime(key, 0);
		const now = run(t, 0, 60);
		const first = t.sitting(now).key;
		t.touch(now + GAP - 60 * S);
		expect(t.sitting(now).key).toBe(first);
		t.touch(now + 3 * GAP);
		const later = t.sitting(now + 3 * GAP);
		expect(later.key).not.toBe(first);
		expect(later.seconds).toBe(0);
	});
});
