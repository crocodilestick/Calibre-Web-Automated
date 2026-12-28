import { beforeEach, describe, expect, it } from 'vitest';
import { editQueue } from './edit-queue.svelte';

describe('edit queue', () => {
	beforeEach(() => {
		editQueue.finish(true);
		editQueue.dismissSummary();
	});

	it('walks the books and ends with a summary', () => {
		editQueue.start([5, 7, 9, 7], '/shelves/2');
		expect(editQueue.total).toBe(3);
		expect(editQueue.current).toBe(5);
		expect(editQueue.advance('saved')).toBe(7);
		expect(editQueue.advance('skipped')).toBe(9);
		expect(editQueue.isLast).toBe(true);
		expect(editQueue.advance('saved')).toBeNull();
		expect(editQueue.active).toBe(false);
		expect(editQueue.returnTo).toBe('/shelves/2');
		expect(editQueue.summary).toEqual({ total: 3, saved: 2, skipped: 1, stopped: false });
	});

	it('back and focus move without recording', () => {
		editQueue.start([1, 2, 3], '/');
		editQueue.advance('skipped');
		expect(editQueue.back()).toBe(1);
		expect(editQueue.back()).toBeNull();
		editQueue.focus(3);
		expect(editQueue.current).toBe(3);
		expect(editQueue.handled).toBe(1);
	});

	it('a later skip does not undo a save', () => {
		editQueue.start([1, 2], '/');
		editQueue.advance('saved');
		editQueue.back();
		editQueue.advance('skipped');
		expect(editQueue.outcomes[1]).toBe('saved');
	});

	it('ending early counts the books not reached', () => {
		editQueue.start([1, 2, 3, 4], '/');
		editQueue.advance('saved');
		editQueue.finish(true);
		expect(editQueue.summary).toEqual({ total: 4, saved: 1, skipped: 0, stopped: true });
	});
});
