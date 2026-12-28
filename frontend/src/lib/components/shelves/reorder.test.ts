import { describe, expect, it } from 'vitest';
import { autoScrollStep, gapAt, gapToIndex, isNoopGap, moveItem } from './reorder';

describe('moveItem', () => {
	const list = ['a', 'b', 'c', 'd'];
	it('moves down', () => expect(moveItem(list, 0, 2)).toEqual(['b', 'c', 'a', 'd']));
	it('moves up', () => expect(moveItem(list, 3, 1)).toEqual(['a', 'd', 'b', 'c']));
	it('is a copy and leaves the input alone', () => {
		const out = moveItem(list, 1, 1);
		expect(out).toEqual(list);
		expect(out).not.toBe(list);
		expect(list).toEqual(['a', 'b', 'c', 'd']);
	});
	it('clamps the target', () => {
		expect(moveItem(list, 1, 99)).toEqual(['a', 'c', 'd', 'b']);
		expect(moveItem(list, 2, -5)).toEqual(['c', 'a', 'b', 'd']);
	});
	it('ignores an out-of-range source', () => expect(moveItem(list, 7, 0)).toEqual(list));
});

describe('gapAt', () => {
	const mids = [10, 30, 50];
	it('counts rows above the pointer', () => {
		expect(gapAt(mids, 0)).toBe(0);
		expect(gapAt(mids, 20)).toBe(1);
		expect(gapAt(mids, 49)).toBe(2);
		expect(gapAt(mids, 100)).toBe(3);
	});
	it('handles an empty list', () => expect(gapAt([], 5)).toBe(0));
});

describe('gapToIndex / isNoopGap', () => {
	it('maps gaps after the source back by one', () => {
		expect(gapToIndex(1, 0)).toBe(0);
		expect(gapToIndex(1, 3)).toBe(2);
		expect(gapToIndex(1, 4)).toBe(3);
	});
	it('detects no-op drops', () => {
		expect(isNoopGap(2, 2)).toBe(true);
		expect(isNoopGap(2, 3)).toBe(true);
		expect(isNoopGap(2, 1)).toBe(false);
		expect(isNoopGap(2, 4)).toBe(false);
	});
	it('agrees with moveItem', () => {
		const list = [0, 1, 2, 3, 4];
		expect(moveItem(list, 1, gapToIndex(1, 4))).toEqual([0, 2, 3, 1, 4]);
		expect(moveItem(list, 3, gapToIndex(3, 0))).toEqual([3, 0, 1, 2, 4]);
	});
});

describe('autoScrollStep', () => {
	it('is zero in the middle', () => expect(autoScrollStep(400, 800)).toBe(0));
	it('scrolls up near the top, faster at the edge', () => {
		expect(autoScrollStep(32, 800)).toBeLessThan(0);
		expect(autoScrollStep(0, 800)).toBe(-16);
		expect(autoScrollStep(-50, 800)).toBe(-16);
	});
	it('scrolls down near the bottom', () => {
		expect(autoScrollStep(780, 800)).toBeGreaterThan(0);
		expect(autoScrollStep(900, 800)).toBe(16);
	});
	it('shrinks the zone on short viewports and guards bad input', () => {
		expect(autoScrollStep(50, 90)).toBe(0);
		expect(autoScrollStep(10, 0)).toBe(0);
	});
});
