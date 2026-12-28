import { describe, expect, it } from 'vitest';
import type { ReaderReview, ReaderReviews } from '$api';
import { bookTabs, tabForKey } from './tabs';

const review = (r: Partial<ReaderReview>): ReaderReview => ({
	id: 1, name: 'sam', mine: false, rating: 8, text: '', shared: true, updated: null, ...r
});
const all = (...items: ReaderReview[]): ReaderReviews => ({ average: null, count: 0, items });

describe('the tabs of a book page', () => {
	it('stay away until there is something to put in them', () => {
		expect(bookTabs(all(), 0)).toEqual([]);
		expect(bookTabs(all(review({ mine: true })), 0)).toEqual([]);
	});
	it('come with a written review, somebody else’s stars or highlights', () => {
		expect(bookTabs(all(review({ mine: true, text: 'Good' })), 0)).toEqual(['about', 'reviews']);
		expect(bookTabs(all(review({})), 0)).toEqual(['about', 'reviews']);
		expect(bookTabs(all(), 3)).toEqual(['about', 'reviews', 'highlights']);
	});
	it('follow the arrow keys round', () => {
		const tabs = bookTabs(all(), 1);
		expect(tabForKey(tabs, 'highlights', 'ArrowRight')).toBe('about');
		expect(tabForKey(tabs, 'about', 'ArrowLeft')).toBe('highlights');
		expect(tabForKey(tabs, 'reviews', 'End')).toBe('highlights');
		expect(tabForKey(tabs, 'reviews', 'a')).toBeNull();
	});
});
