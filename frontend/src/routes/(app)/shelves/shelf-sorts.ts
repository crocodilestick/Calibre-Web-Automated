import type { SortOption } from '$lib/sorts';

/** The orders /shelves/<id> accepts (cps/api/shelves.py SHELF_SORT_ORDERS); 'stored' is the default. */
export type ShelfSort =
	| 'stored'
	| 'shelfnew'
	| 'shelfold'
	| 'abc'
	| 'zyx'
	| 'new'
	| 'old'
	| 'lastread'
	| 'pubnew'
	| 'pubold'
	| 'authaz'
	| 'authza'
	| 'ratingdesc'
	| 'ratingasc'
	| 'pagesasc'
	| 'pagesdesc';

export const SHELF_SORTS: SortOption<ShelfSort>[] = [
	{ value: 'stored', label: 'Shelf order' },
	{ value: 'shelfnew', label: 'Added to shelf (newest)' },
	{ value: 'shelfold', label: 'Added to shelf (oldest)' },
	{ value: 'abc', label: 'Title (A–Z)' },
	{ value: 'zyx', label: 'Title (Z–A)' },
	{ value: 'new', label: 'Date added (newest)' },
	{ value: 'old', label: 'Date added (oldest)' },
	{ value: 'lastread', label: 'Last read' },
	{ value: 'pubnew', label: 'Published (newest)' },
	{ value: 'pubold', label: 'Published (oldest)' },
	{ value: 'authaz', label: 'Author (A–Z)' },
	{ value: 'authza', label: 'Author (Z–A)' },
	{ value: 'ratingdesc', label: 'Rating (highest)' },
	{ value: 'ratingasc', label: 'Rating (lowest)' },
	{ value: 'pagesasc', label: 'Pages (fewest)' },
	{ value: 'pagesdesc', label: 'Pages (most)' }
];

export const SHELF_SORT_VALUES = SHELF_SORTS.map((s) => s.value);

/**
 * The orders /magic-shelves/<id>/books accepts (MAGIC_SORT_ORDERS), plus 'stored',
 * the default, which uses the order the user last picked in the classic view.
 */
export type MagicShelfSort =
	| 'stored'
	| 'new'
	| 'old'
	| 'lastread'
	| 'abc'
	| 'zyx'
	| 'pubnew'
	| 'pubold'
	| 'authaz'
	| 'authza'
	| 'seriesasc'
	| 'seriesdesc'
	| 'seriesnameasc'
	| 'seriesnamedesc'
	| 'ratingdesc'
	| 'ratingasc'
	| 'pagesasc'
	| 'pagesdesc';

export const MAGIC_SHELF_SORTS: SortOption<MagicShelfSort>[] = [
	{ value: 'stored', label: 'Default' },
	{ value: 'new', label: 'Date added (newest)' },
	{ value: 'old', label: 'Date added (oldest)' },
	{ value: 'lastread', label: 'Last read' },
	{ value: 'abc', label: 'Title (A–Z)' },
	{ value: 'zyx', label: 'Title (Z–A)' },
	{ value: 'authaz', label: 'Author (A–Z)' },
	{ value: 'authza', label: 'Author (Z–A)' },
	{ value: 'pubnew', label: 'Published (newest)' },
	{ value: 'pubold', label: 'Published (oldest)' },
	{ value: 'seriesnameasc', label: 'Series, then number (A–Z)' },
	{ value: 'seriesnamedesc', label: 'Series, then number (Z–A)' },
	{ value: 'seriesasc', label: 'Series index (ascending)' },
	{ value: 'seriesdesc', label: 'Series index (descending)' },
	{ value: 'ratingdesc', label: 'Rating (highest)' },
	{ value: 'ratingasc', label: 'Rating (lowest)' },
	{ value: 'pagesasc', label: 'Pages (fewest)' },
	{ value: 'pagesdesc', label: 'Pages (most)' }
];

export const MAGIC_SHELF_SORT_VALUES = MAGIC_SHELF_SORTS.map((s) => s.value);

/** A route id, or null when it isn't a positive integer. */
export function idFrom(param: string): number | null {
	const id = Number(param);
	return /^\d+$/.test(param) && Number.isSafeInteger(id) && id > 0 ? id : null;
}

export function bookCount(count: number): string {
	return `${count.toLocaleString()} ${count === 1 ? 'book' : 'books'}`;
}
