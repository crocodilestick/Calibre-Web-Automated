import { describe, expect, it } from 'vitest';
import { BOOK_SORTS, BOOK_SORT_VALUES, columnSorts, sortedColumn } from './sorts';

describe('sorts', () => {
	it('has unique values matching the options', () => {
		expect(BOOK_SORT_VALUES).toEqual(BOOK_SORTS.map((s) => s.value));
		expect(new Set(BOOK_SORT_VALUES).size).toBe(BOOK_SORT_VALUES.length);
		expect(BOOK_SORTS.every((s) => s.label.length > 0)).toBe(true);
	});
});

describe('columnSorts', () => {
	it('offers both orders for numeric columns only', () => {
		const columns = [
			{ id: 1, name: 'Goodreads Rating', datatype: 'float' },
			{ id: 2, name: 'Genre', datatype: 'text' }
		];
		expect(columnSorts(columns).map((s) => s.value)).toEqual(['cc1desc', 'cc1asc']);
		expect(columnSorts()).toEqual([]);
	});
});

describe('sortedColumn', () => {
	it('names the column, and nothing for other sorts', () => {
		const columns = [{ id: 1, name: 'Goodreads Rating' }];
		expect(sortedColumn('cc1asc', columns)).toBe('Goodreads Rating');
		expect(sortedColumn('cc2asc', columns)).toBeUndefined();
		expect(sortedColumn('new', columns)).toBeUndefined();
	});
});
