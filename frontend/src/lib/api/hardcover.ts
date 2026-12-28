// Hardcover review queue and auto-fetch trigger (cps/api/hardcover.py), admin only.
import { api } from './client';
import type { BookListItem, Paged } from './types';

type Opts = { fetch?: typeof fetch };

export interface HardcoverCandidate {
	id: string;
	title: string;
	authors: string[];
	url: string | null;
	cover_url: string | null;
	description: string;
	series: string | null;
	series_index: string | null;
	publisher: string | null;
	published_date: string | null;
	identifiers: Record<string, string>;
	/** 0..1, or null when the task stored no score. */
	confidence: number | null;
	reason: string | null;
}

export interface HardcoverMatch {
	id: number;
	book_id: number;
	book_title: string;
	book_authors: string;
	search_query: string;
	created_at: string;
	/** null when the book has since been deleted from the library. */
	book: BookListItem | null;
	candidates: HardcoverCandidate[];
}

export interface HardcoverMatches extends Paged<HardcoverMatch> {
	hardcover_configured: boolean;
}

export type HardcoverTaskStatus = 'waiting' | 'running' | 'finished' | 'failed' | 'ended' | 'cancelled' | 'unknown';

export interface HardcoverAutoFetchStatus {
	hardcover_configured: boolean;
	running: boolean;
	pending_matches: number;
	task: {
		status: HardcoverTaskStatus;
		progress: number;
		error: string | null;
		user: string;
		added: string | null;
		books_processed: number;
		auto_matched: number;
		queued_for_review: number;
		skipped_no_results: number;
		errors: number;
	} | null;
}

export type HardcoverAction = 'accept' | 'reject' | 'skip' | 'undo';

export const hardcover = {
	matches: (query: { page?: number; per_page?: number } = {}, o: Opts = {}) =>
		api.get<HardcoverMatches>('/admin/hardcover/matches', query, o),
	/** Matches the lookup was sure of and applied by itself, newest first. */
	applied: (query: { page?: number; per_page?: number } = {}, o: Opts = {}) =>
		api.get<HardcoverMatches>('/admin/hardcover/matches', { ...query, applied: 1 }, o),
	/** result_id picks a candidate for accept; the top one is used when omitted. */
	review: (id: number, action: HardcoverAction, resultId?: string) =>
		api.post<{ id: number; action: HardcoverAction; result_id?: string; book_id?: number }>(
			`/admin/hardcover/matches/${id}`,
			{ action, ...(resultId !== undefined ? { result_id: resultId } : {}) }
		),
	rejectAll: () => api.post<{ count: number }>('/admin/hardcover/matches/reject-all'),
	status: (o: Opts = {}) => api.get<HardcoverAutoFetchStatus>('/admin/hardcover/auto-fetch', undefined, o),
	autoFetch: () => api.post<HardcoverAutoFetchStatus>('/admin/hardcover/auto-fetch'),
	stop: () => api.delete<HardcoverAutoFetchStatus>('/admin/hardcover/auto-fetch')
};
