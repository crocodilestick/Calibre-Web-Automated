import { api } from './client';
import type { RequestOptions } from './client';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

/** Ratings are on calibre's 0-10 scale, two per star. */
export interface RatingSummary {
	/** Of the people who use this CWA; null while nobody has rated. */
	average: number | null;
	count: number;
}

export interface ReaderReview {
	id: number;
	name: string;
	mine: boolean;
	rating: number | null;
	/** Plain text, '' for stars alone. */
	text: string;
	/** False: only its writer sees it. */
	shared: boolean;
	updated: string | null;
}

/** Your own first, then the newest. */
export interface ReaderReviews extends RatingSummary {
	items: ReaderReview[];
}

export type ReviewChanges = Partial<Pick<ReaderReview, 'rating' | 'text' | 'shared'>>;

export const REVIEW_MAX = 10000;

/** Every call answers with the book's reviews as they are now. */
export const readerReviews = {
	list: (bookId: number, opts?: Opts) => api.get<ReaderReviews>(`/books/${bookId}/reviews`, undefined, opts),
	/** Changes yours; what is left out stays. Without stars and text it is deleted. */
	save: (bookId: number, changes: ReviewChanges) => api.patch<ReaderReviews>(`/books/${bookId}/review`, changes),
	remove: (bookId: number) => api.delete<ReaderReviews>(`/books/${bookId}/review`),
	/** Somebody else's, for administrators. */
	removeOther: (bookId: number, id: number) => api.delete<ReaderReviews>(`/books/${bookId}/reviews/${id}`)
};
