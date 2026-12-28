import { beforeEach, describe, expect, it, vi } from 'vitest';
import { hiddenTasks, MAX_HIDDEN } from './hidden-tasks.svelte';

const store = new Map<string, string>();
vi.stubGlobal('localStorage', {
	getItem: (k: string) => store.get(k) ?? null,
	setItem: (k: string, v: string) => store.set(k, v),
	removeItem: (k: string) => store.delete(k)
});

describe('hidden tasks', () => {
	beforeEach(() => {
		store.clear();
		hiddenTasks.load(1);
	});

	it('remembers hidden rows per account', () => {
		hiddenTasks.hide(['download:1', 'task:a']);
		hiddenTasks.load(2);
		expect([...hiddenTasks.keys]).toEqual([]);
		hiddenTasks.load(1);
		expect([...hiddenTasks.keys]).toEqual(['download:1', 'task:a']);
		hiddenTasks.show(['task:a']);
		hiddenTasks.load(1);
		expect([...hiddenTasks.keys]).toEqual(['download:1']);
	});

	it('keeps what another tab hid meanwhile', () => {
		store.set('cwa-hidden-tasks:1', '["download:7"]');
		hiddenTasks.hide(['download:8']);
		expect([...hiddenTasks.keys]).toEqual(['download:7', 'download:8']);
	});

	it('forgets the oldest beyond the limit, and survives a broken entry', () => {
		hiddenTasks.hide(Array.from({ length: MAX_HIDDEN + 5 }, (_, i) => `download:${i}`));
		expect(hiddenTasks.keys.size).toBe(MAX_HIDDEN);
		expect(hiddenTasks.keys.has('download:4')).toBe(false);
		store.set('cwa-hidden-tasks:1', '{oops');
		hiddenTasks.load(1);
		expect(hiddenTasks.keys.size).toBe(0);
	});
});
