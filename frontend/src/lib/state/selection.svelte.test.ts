import { beforeEach, describe, expect, it } from 'vitest';
import { selection } from './selection.svelte';

const ids = () => [...selection.ids];

describe('selection clicks', () => {
	beforeEach(() => {
		selection.exit();
		selection.start();
		selection.pageIds = [10, 11, 12, 13, 14, 15];
		selection.matching = null;
	});

	it('toggles with a plain or ctrl click', () => {
		selection.click(11);
		selection.click(13, { ctrlKey: true });
		expect(ids()).toEqual([11, 13]);
		selection.click(11, { metaKey: true });
		expect(ids()).toEqual([13]);
	});

	it('shift-click selects from the anchor, either direction', () => {
		selection.click(11);
		selection.click(14, { shiftKey: true });
		expect(ids().sort()).toEqual([11, 12, 13, 14]);
		selection.clear();
		selection.click(14);
		selection.click(12, { shiftKey: true });
		expect(ids().sort()).toEqual([12, 13, 14]);
	});

	it('a second shift-click redraws from the same anchor without dropping', () => {
		selection.click(10);
		selection.click(12, { shiftKey: true });
		selection.click(15, { shiftKey: true });
		expect(ids().sort()).toEqual([10, 11, 12, 13, 14, 15]);
	});

	it('shift-click from an unselected anchor unselects the range', () => {
		selection.selectPage();
		selection.click(12); // unselects 12, anchor 12
		selection.click(14, { shiftKey: true });
		expect(ids().sort()).toEqual([10, 11, 15]);
	});

	it('shift-click without an anchor just toggles', () => {
		selection.click(13, { shiftKey: true });
		expect(ids()).toEqual([13]);
	});

	it('inverts the page', () => {
		selection.click(10);
		selection.click(11);
		selection.invertPage();
		expect(ids().sort()).toEqual([12, 13, 14, 15]);
	});
});

describe('select all matching', () => {
	beforeEach(() => {
		selection.exit();
		selection.start();
		selection.pageIds = [1, 2];
	});

	it('reads every page of the list', async () => {
		const all = Array.from({ length: 450 }, (_, i) => i + 1);
		const seen: number[] = [];
		selection.matching = {
			total: all.length,
			fetch: async (page, perPage) => {
				seen.push(page);
				return {
					items: all.slice((page - 1) * perPage, page * perPage).map((id) => ({ id })),
					pages: Math.ceil(all.length / perPage)
				};
			}
		};
		await selection.selectAllMatching();
		expect(selection.count).toBe(450);
		expect(seen).toEqual([1, 2, 3]);
		expect(selection.capped).toBe(false);
	});

	it('stops at the bulk cap', async () => {
		const all = Array.from({ length: 700 }, (_, i) => i + 1);
		selection.matching = {
			total: all.length,
			fetch: async (page, perPage) => ({
				items: all.slice((page - 1) * perPage, page * perPage).map((id) => ({ id })),
				pages: Math.ceil(all.length / perPage)
			})
		};
		await selection.selectAllMatching();
		expect(selection.count).toBe(500);
		expect(selection.capped).toBe(true);
	});
});
