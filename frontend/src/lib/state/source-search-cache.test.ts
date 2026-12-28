import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const search = vi.fn();
vi.mock('$api', () => ({ sources: { search: (...a: unknown[]) => search(...a) } }));

const { cachedSearch, cacheKey, rememberMore, clearSourceSearchCache } = await import('./source-search-cache');

const result = (n: number) => ({ items: [{ id: `r${n}` }], page: 1, found: 1, has_more: false, source: { id: 's' } });

describe('download source search cache', () => {
	beforeEach(() => {
		clearSourceSearchCache();
		search.mockReset();
	});
	afterEach(() => vi.useRealTimers());

	it('asks each source once per search, even when switching back and forth', async () => {
		search.mockImplementation(async (source: string) => result(source === 'a' ? 1 : 2));
		await cachedSearch('a', 'dune', 'ebooks', 'both');
		await cachedSearch('b', 'dune', 'ebooks', 'both');
		const again = await cachedSearch('a', 'dune', 'ebooks', 'both');
		await cachedSearch('b', 'dune', 'ebooks', 'both');
		expect(search).toHaveBeenCalledTimes(2);
		expect(again.items[0].id).toBe('r1');
	});

	it('shares one request between a hover preload and the click', async () => {
		search.mockResolvedValue(result(1));
		await Promise.all([cachedSearch('a', 'x', 'ebooks', 'both'), cachedSearch('a', 'x', 'ebooks', 'both')]);
		expect(search).toHaveBeenCalledTimes(1);
	});

	it('searches again for a different query, kind or scope', async () => {
		search.mockResolvedValue(result(1));
		await cachedSearch('a', 'x', 'ebooks', 'both');
		await cachedSearch('a', 'y', 'ebooks', 'both');
		await cachedSearch('a', 'x', 'audiobooks', 'both');
		await cachedSearch('a', 'x', 'ebooks', 'title');
		expect(search).toHaveBeenCalledTimes(4);
	});

	it('forgets failures and old results', async () => {
		vi.useFakeTimers();
		search.mockRejectedValueOnce(new Error('down')).mockResolvedValue(result(1));
		await expect(cachedSearch('a', 'x', 'ebooks', 'both')).rejects.toThrow('down');
		await cachedSearch('a', 'x', 'ebooks', 'both');
		expect(search).toHaveBeenCalledTimes(2);
		vi.advanceTimersByTime(6 * 60_000);
		await cachedSearch('a', 'x', 'ebooks', 'both');
		expect(search).toHaveBeenCalledTimes(3);
	});

	it('keeps pages loaded with More', async () => {
		search.mockResolvedValue(result(1));
		await cachedSearch('a', 'x', 'ebooks', 'both');
		rememberMore(cacheKey('a', 'x', 'ebooks', 'both'), { ...result(1), items: [{ id: 'r1' }, { id: 'r9' }], page: 2 } as never);
		const back = await cachedSearch('a', 'x', 'ebooks', 'both');
		expect(back.page).toBe(2);
		expect(back.items).toHaveLength(2);
		expect(search).toHaveBeenCalledTimes(1);
	});
});
