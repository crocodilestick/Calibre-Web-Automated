import type { ReaderReviews } from '$api';

export type BookTab = 'about' | 'reviews' | 'highlights';

/** The tabs of a book's page, or none: a book with nothing but its description, and perhaps
 *  your own stars, stays one plain page. */
export function bookTabs(reviews: ReaderReviews, highlights: number): BookTab[] {
	const written = reviews.items.some((r) => !r.mine || r.text);
	if (!written && !highlights) return [];
	return highlights ? ['about', 'reviews', 'highlights'] : ['about', 'reviews'];
}

/** Where an arrow, Home or End key goes from `current`; null for other keys. */
export function tabForKey(tabs: BookTab[], current: BookTab, key: string): BookTab | null {
	const at = tabs.indexOf(current);
	if (key === 'ArrowRight') return tabs[(at + 1) % tabs.length];
	if (key === 'ArrowLeft') return tabs[(at - 1 + tabs.length) % tabs.length];
	if (key === 'Home') return tabs[0];
	if (key === 'End') return tabs[tabs.length - 1];
	return null;
}
