// Merge books (cps/api/merge.py): POST /books/merge/preview and /books/merge.
import { api } from './client';
import type { BookListItem } from './types';

export interface MergeFormat {
	format: string;
	from_id: number;
	from_title: string;
}

export interface MergePreview {
	target: BookListItem;
	sources: BookListItem[];
	/** Formats the kept book gains, and which book each comes from. */
	formats_gained: MergeFormat[];
	/** Formats the kept book (or an earlier source) already has; dropped with their book. */
	formats_skipped: MergeFormat[];
	resulting_formats: string[];
	/** Books deleted by the merge. */
	deleted: { id: number; title: string }[];
}

export interface MergeResult {
	target_id: number;
	formats_added: string[];
	deleted: number[];
	failed: { id: number; code: string; message: string }[];
}

export const merge = {
	preview: (targetId: number, sourceIds: number[]) =>
		api.post<MergePreview>('/books/merge/preview', { target_id: targetId, source_ids: sourceIds }),
	run: (targetId: number, sourceIds: number[]) =>
		api.post<MergeResult>('/books/merge', { target_id: targetId, source_ids: sourceIds })
};
