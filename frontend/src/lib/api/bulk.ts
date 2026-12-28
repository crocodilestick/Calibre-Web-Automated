// One action over many books (cps/api/bulk.py): POST /books/bulk.
import { api, API_ROOT } from './client';

export const BULK_MAX = 500;

export type BulkAction =
	| 'delete'
	| 'archive'
	| 'unarchive'
	| 'read'
	| 'unread'
	| 'add_to_shelf'
	| 'remove_from_shelf'
	| 'send'
	| 'convert'
	| 'kobo_resend';

export interface BulkFailure {
	id: number;
	code: string;
	message: string;
}

export interface BulkResult {
	action: BulkAction;
	ok: number[];
	failed: BulkFailure[];
}

export interface BulkCount {
	name: string;
	count: number;
}

/** What the selected books hold now (POST /books/bulk/summary). */
export interface BulkSummary {
	book_ids: number[];
	count: number;
	tags: BulkCount[];
	series: BulkCount[];
	publishers: BulkCount[];
	authors: BulkCount[];
	languages: (BulkCount & { code: string })[];
	formats: BulkCount[];
}

/** Fields set to one value on every book; null clears. Rating is 0–10 (half stars). */
export interface BulkSet {
	authors?: string[];
	series?: string | null;
	publisher?: string | null;
	languages?: string[];
	rating?: number | null;
	pubdate?: string | null;
}

export interface BulkEdit {
	add_tags?: string[];
	remove_tags?: string[];
	set?: BulkSet;
	/** Number the series in selection order, from start, by step. */
	series_numbering?: { mode: 'keep' } | { mode: 'title' } | { mode: 'sequential'; start: number; step?: number };
}

export interface BulkEditResult {
	ok: number[];
	failed: BulkFailure[];
}

export const bulk = {
	/** shelf_id for add_to_shelf / remove_from_shelf; format (preferred) and email (recipients, comma-separated; default the user's own) for send; to for convert. */
	run: (action: BulkAction, bookIds: number[], extra: { shelf_id?: number; format?: string; to?: string; email?: string } = {}) =>
		api.post<BulkResult>('/books/bulk', { action, book_ids: bookIds, ...extra }),
	summary: (bookIds: number[]) => api.post<BulkSummary>('/books/bulk/summary', { book_ids: bookIds }),
	edit: (bookIds: number[], changes: BulkEdit) =>
		api.post<BulkEditResult>('/books/bulk/edit', { book_ids: bookIds, ...changes }),
	/** A plain link: the browser downloads the zip itself. */
	downloadUrl: (bookIds: number[], format = '') =>
		`${API_ROOT}/books/bulk/download?ids=${bookIds.join(',')}${format ? `&format=${encodeURIComponent(format)}` : ''}`
};
