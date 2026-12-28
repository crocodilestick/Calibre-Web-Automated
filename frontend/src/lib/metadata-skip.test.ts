import { beforeEach, describe, expect, it } from 'vitest';
import { SKIP_KEY, isTicked, loadSkipped, rememberTick } from './metadata-skip';

const store = new Map<string, string>();
beforeEach(() => {
	store.clear();
	(globalThis as { localStorage?: unknown }).localStorage = {
		getItem: (k: string) => store.get(k) ?? null,
		setItem: (k: string, v: string) => void store.set(k, v)
	};
});

describe('remembered unticked metadata fields (#649)', () => {
	it('an unticked cover stays unticked on the next fetch', () => {
		let skipped = loadSkipped();
		expect(isTicked(undefined, skipped, 'cover')).toBe(true);
		skipped = rememberTick(skipped, 'cover', false);
		expect(JSON.parse(store.get(SKIP_KEY)!)).toEqual(['cover']);
		const later = loadSkipped();
		expect(isTicked(undefined, later, 'cover')).toBe(false);
		expect(isTicked(undefined, later, 'title')).toBe(true);
	});

	it("this search's own tick wins over the remembered default", () => {
		const skipped = new Set(['cover']);
		expect(isTicked(false, skipped, 'cover')).toBe(true); // own: not unticked
		expect(isTicked(true, new Set(), 'tags')).toBe(false);
	});

	it('ticking again forgets it', () => {
		const skipped = rememberTick(new Set(['cover', 'tags']), 'cover', true);
		expect([...skipped]).toEqual(['tags']);
		expect(loadSkipped()).toEqual(new Set(['tags']));
	});

	it('bad or missing storage starts with everything ticked', () => {
		store.set(SKIP_KEY, '{nope');
		expect(loadSkipped().size).toBe(0);
		store.set(SKIP_KEY, '{"cover":true}');
		expect(loadSkipped().size).toBe(0);
		delete (globalThis as { localStorage?: unknown }).localStorage;
		expect(loadSkipped().size).toBe(0);
		expect([...rememberTick(new Set(), 'cover', false)]).toEqual(['cover']); // still works for the page
	});
});
