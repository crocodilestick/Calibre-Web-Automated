import { describe, expect, it } from 'vitest';
import { BOOK_SORTS, BOOK_SORT_VALUES } from './sorts';

describe('sorts', () => {
	it('has unique values matching the options', () => {
		expect(BOOK_SORT_VALUES).toEqual(BOOK_SORTS.map((s) => s.value));
		expect(new Set(BOOK_SORT_VALUES).size).toBe(BOOK_SORT_VALUES.length);
		expect(BOOK_SORTS.every((s) => s.label.length > 0)).toBe(true);
	});
});
