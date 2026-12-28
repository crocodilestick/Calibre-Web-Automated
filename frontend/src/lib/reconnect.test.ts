import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mayReload, whenServerIsBack } from './reconnect';

const page = Object.assign(new EventTarget(), { visibilityState: 'visible' });

beforeEach(() => {
	vi.useFakeTimers();
	page.visibilityState = 'visible';
	vi.stubGlobal('window', new EventTarget());
	vi.stubGlobal('document', page);
});
afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('whenServerIsBack', () => {
	it('keeps checking until the server answers, then calls back once', async () => {
		let up = false;
		const check = vi.fn(async () => up);
		const back = vi.fn();
		whenServerIsBack(back, check);
		await vi.advanceTimersByTimeAsync(5000);
		expect(check).toHaveBeenCalledTimes(2);
		expect(back).not.toHaveBeenCalled();
		up = true;
		await vi.advanceTimersByTimeAsync(600000);
		expect(check).toHaveBeenCalledTimes(3);
		expect(back).toHaveBeenCalledTimes(1);
	});

	it('checks less often when the server stays away', async () => {
		const check = vi.fn(async () => false);
		const stop = whenServerIsBack(() => {}, check);
		await vi.advanceTimersByTimeAsync(130000);
		const early = check.mock.calls.length;
		await vi.advanceTimersByTimeAsync(600000);
		expect(check.mock.calls.length - early).toBe(10);
		stop();
	});

	it('checks at once when the device is back online', async () => {
		const back = vi.fn();
		whenServerIsBack(back, async () => true);
		window.dispatchEvent(new Event('online'));
		await vi.advanceTimersByTimeAsync(0);
		expect(back).toHaveBeenCalledTimes(1);
	});

	it('waits in the background and goes on when someone returns', async () => {
		const check = vi.fn(async () => true);
		const back = vi.fn();
		whenServerIsBack(back, check);
		page.visibilityState = 'hidden';
		await vi.advanceTimersByTimeAsync(300000);
		expect(check).not.toHaveBeenCalled();
		page.visibilityState = 'visible';
		page.dispatchEvent(new Event('visibilitychange'));
		await vi.advanceTimersByTimeAsync(0);
		expect(back).toHaveBeenCalledTimes(1);
	});

	it('stops when the page is left, also during a check', async () => {
		let answer: (up: boolean) => void = () => {};
		const back = vi.fn();
		const stop = whenServerIsBack(back, () => new Promise((done) => (answer = done)));
		await vi.advanceTimersByTimeAsync(2000);
		stop();
		answer(true);
		await vi.advanceTimersByTimeAsync(60000);
		expect(back).not.toHaveBeenCalled();
	});
});

describe('mayReload', () => {
	it('allows three quick reloads, then one a minute', () => {
		const kept = new Map<string, string>();
		const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
		expect([0, 1000, 2000, 3000].map((t) => mayReload(t, store))).toEqual([true, true, true, false]);
		expect(mayReload(62000, store)).toBe(true);
		expect(mayReload(63000, store)).toBe(false);
		expect([700000, 701000].map((t) => mayReload(t, store))).toEqual([true, true]);
	});
});
