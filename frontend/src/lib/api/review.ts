// Review list (cps/api/review.py), admin only: books ingest added, and what the fetch changed.
import { api } from './client';
import type { BookListItem, Paged } from './types';

type Opts = { fetch?: typeof fetch };

export const REVIEW_FLAGS = ['weak_match', 'no_match', 'possible_duplicate', 'missing_basics', 'no_cover'] as const;
export type ReviewFlag = (typeof REVIEW_FLAGS)[number];
export type ReviewSide = 'file' | 'fetched';

export interface ReviewMatch {
	/** How automatic fetching went (cps/services/metadata_history.py). */
	state: 'applied' | 'nothing_new' | 'no_match' | 'unsure' | 'no_answer' | 'skipped';
	providers: string[];
	/** What the match rests on; chosen: an admin picked it. */
	reason: 'isbn' | 'title_author' | 'title' | 'subtitle' | 'chosen' | null;
	/** The nearest result that was turned down, and why. */
	closest: {
		title: string;
		authors: string[];
		url: string | null;
		provider: string;
		reason: 'title' | 'subtitle' | 'author' | 'language' | 'volume' | 'about_the_book' | null;
	} | null;
}

export interface ReviewItem {
	book_id: number;
	book: BookListItem;
	added_at: string;
	source: 'folder' | 'upload' | 'request';
	/** The user who uploaded or requested it, or the ingest subfolder it was dropped into. */
	sent_by: string | null;
	filename: string | null;
	/** The file joined a book that was already in the library. */
	merged: boolean;
	flags: ReviewFlag[];
	/** null when automatic metadata fetch was off. */
	match: ReviewMatch | null;
	/** The first metadata fetch is still waiting or running. */
	fetching: boolean;
	/** Fields the fetch changed. */
	changed: string[];
	reviewed_at: string | null;
	reviewed_by: string | null;
	/** Hidden from everyone until it is approved. */
	held: boolean;
}

export interface ReviewSummary {
	/** "Hold new books for review" is on. */
	holding: boolean;
	/** Books hidden right now; can be more than 0 with holding off. */
	held: number;
	/** Download requests waiting for an admin's OK. */
	requests: number;
	/** What children asked for and uploaded; null when there is no child's account. */
	kids: number | null;
	/** Hardcover matches to look at; null without a token and with none waiting. */
	hardcover: number | null;
	/** Groups the last duplicate scan left; 0 while duplicate notifications are off. */
	duplicates: number;
}

export type ReviewValue = string | string[] | number | Record<string, string> | { name: string; index: number } | null;

export interface ReviewField {
	name: string;
	/** Where the fetched value came from. */
	provider: string;
	/** Cover values are image URLs, or null for no cover. */
	file: ReviewValue;
	fetched: ReviewValue;
	/** What the book has now; "other" after someone edited it. */
	current: ReviewSide | 'other';
	now: ReviewValue;
	/** Sides that can't be picked, because their value was not kept. */
	gone: ReviewSide[];
}

export interface ReviewDetail extends ReviewItem {
	fields: ReviewField[];
	/** The book's metadata today, without the cover. */
	values: Record<string, ReviewValue>;
}

export interface ReviewList extends Paged<ReviewItem> {
	/** Missing on the reviewed list. ready: no flags, and the metadata fetch is over. */
	counts?: Record<'all' | 'flagged' | 'ready' | ReviewFlag, number>;
}

export type ReviewAction = 'approve' | 'restore' | 'apply_match';

export interface ReviewBulkResult {
	action: ReviewAction;
	count: number;
	failed: { id: number; code: string; message: string }[];
}

export const review = {
	list: (query: { state?: 'waiting' | 'reviewed'; show?: string; page?: number; per_page?: number } = {}, o: Opts = {}) =>
		api.get<ReviewList>('/admin/review', query, o),
	get: (bookId: number, o: Opts = {}) => api.get<ReviewDetail>(`/admin/review/${bookId}`, undefined, o),
	/** Save the picked side of each field and take the book off the list. */
	approve: (bookId: number, use: Record<string, ReviewSide> = {}) =>
		api.post<ReviewDetail>(`/admin/review/${bookId}`, { action: 'approve', use }),
	/** Save the picked sides without approving; also works on a reviewed book. */
	restore: (bookId: number, use: Record<string, ReviewSide>) =>
		api.post<ReviewDetail>(`/admin/review/${bookId}`, { action: 'restore', use }),
	/** Take the closest result the fetch had turned down. */
	applyMatch: (bookId: number) => api.post<ReviewDetail>(`/admin/review/${bookId}`, { action: 'apply_match' }),
	bulk: (action: ReviewAction, ids: number[]) => api.post<ReviewBulkResult>('/admin/review/bulk', { action, ids }),
	summary: (o: Opts = {}) => api.get<ReviewSummary>('/admin/review/summary', undefined, o),
	approveHeld: () => api.post<ReviewBulkResult>('/admin/review/bulk', { action: 'approve', held: true }),
	approveUnflagged: () => api.post<ReviewBulkResult>('/admin/review/bulk', { action: 'approve', unflagged: true })
};
