import type { BookSort } from '$api';

export interface SortOption<T extends string = BookSort> {
	value: T;
	label: string;
}

/** The book orders /books, /browse and /search accept. */
export const BOOK_SORTS: SortOption[] = [
	{ value: 'new', label: 'Date added (newest)' },
	{ value: 'old', label: 'Date added (oldest)' },
	{ value: 'lastread', label: 'Last read' },
	{ value: 'abc', label: 'Title (A–Z)' },
	{ value: 'zyx', label: 'Title (Z–A)' },
	{ value: 'authaz', label: 'Author (A–Z)' },
	{ value: 'authza', label: 'Author (Z–A)' },
	{ value: 'pubnew', label: 'Published (newest)' },
	{ value: 'pubold', label: 'Published (oldest)' },
	{ value: 'seriesasc', label: 'Series index (ascending)' },
	{ value: 'seriesdesc', label: 'Series index (descending)' },
	{ value: 'ratingdesc', label: 'Rating (highest)' },
	{ value: 'ratingasc', label: 'Rating (lowest)' },
	{ value: 'pagesasc', label: 'Pages (fewest)' },
	{ value: 'pagesdesc', label: 'Pages (most)' }
];

export const BOOK_SORT_VALUES = BOOK_SORTS.map((s) => s.value);

/** Custom columns with one number per book, which the server can sort by (cps/api/sorting.py). */
export const NUMERIC_COLUMNS = new Set(['int', 'float', 'rating']);

/** Two orders for every numeric custom column of the library. */
export function columnSorts(columns: { id: number; name: string; datatype: string }[] = []): SortOption<string>[] {
	return columns
		.filter((c) => NUMERIC_COLUMNS.has(c.datatype))
		.flatMap((c) => [
			{ value: `cc${c.id}desc`, label: `${c.name} ↓` },
			{ value: `cc${c.id}asc`, label: `${c.name} ↑` }
		]);
}

/** The name of the custom column a list is sorted by. The heading's typeface has no arrows. */
export function sortedColumn(sort: string, columns: { id: number; name: string }[] = []): string | undefined {
	const id = /^cc(\d+)(?:asc|desc)$/.exec(sort)?.[1];
	return id ? columns.find((c) => c.id === Number(id))?.name : undefined;
}
