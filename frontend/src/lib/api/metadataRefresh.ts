// Fetching metadata again for chosen books (cps/api/metadata_refresh.py).
import { api, type RequestOptions } from './client';
import type { FetchedChange, FetchedField } from './metadata';
import type { BookListItem, Paged } from './types';

type Opts = Pick<RequestOptions, 'fetch'>;

export const REFRESH_FIELDS: FetchedField[] = [
	'cover', 'title', 'authors', 'series', 'description', 'tags', 'publisher', 'published_date', 'rating', 'identifiers'
];

export type RefreshMode = 'fill' | 'replace';
export const REFRESH_GROUPS = ['changed', 'unmatched', 'same', 'unanswered', 'waiting'] as const;
export type RefreshGroup = (typeof REFRESH_GROUPS)[number];

export interface RefreshRun {
	id: number;
	started_at: string;
	started_by: string;
	mode: RefreshMode;
	fields: FetchedField[];
	total: number;
	/** Not looked up yet. */
	waiting: number;
	changed: number;
	running: boolean;
}

export interface RefreshOverview {
	/** The background worker is there to do it. */
	available: boolean;
	/** What automatic fetching may touch. */
	fields: FetchedField[];
	/** Duplicates are removed automatically, which a new title or author can set off. */
	removes_duplicates: boolean;
	runs: RefreshRun[];
}

export interface RefreshedBook {
	book: BookListItem;
	/** null: still waiting. */
	outcome: 'applied' | 'nothing_new' | 'no_match' | 'unsure' | 'no_answer' | 'skipped' | 'gone' | null;
	changes: FetchedChange[];
	undone: boolean;
	can_undo: boolean;
	/** What came nearest when nothing was sure enough. */
	closest: { title: string; authors: string[]; provider: string | null } | null;
}

export interface RefreshDetail extends Paged<RefreshedBook> {
	run: RefreshRun;
	counts: Record<RefreshGroup | 'all', number>;
	/** From all pages: books whose change can be undone, and books worth another try. */
	undoable: number[];
	again: number[];
}

export const UNDO_BOOKS = 25;

export const metadataRefresh = {
	start: (bookIds: number[], mode: RefreshMode, fields: FetchedField[]) =>
		api.post<{ run: RefreshRun }>('/books/bulk/refresh', { book_ids: bookIds, mode, fields }),
	overview: (o: Opts = {}) => api.get<RefreshOverview>('/metadata/refreshes', undefined, o),
	get: (id: number, show: RefreshGroup | 'all', page: number, o: Opts = {}) =>
		api.get<RefreshDetail>(`/metadata/refreshes/${id}`, { show, page, per_page: 30 }, o),
	stop: (id: number) => api.post<{ run: RefreshRun }>(`/metadata/refreshes/${id}/stop`),
	/** At most UNDO_BOOKS at a time. `kept`: books where a field edited since stayed. */
	undo: (id: number, bookIds: number[]) =>
		api.post<{ done: number[]; kept: number; failed: { id: number; message: string }[] }>(`/metadata/refreshes/${id}/undo`, { book_ids: bookIds })
};
