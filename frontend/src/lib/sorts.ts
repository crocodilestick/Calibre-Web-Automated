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
