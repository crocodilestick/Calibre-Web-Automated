// Copy another Calibre library into this one (/api/v1/admin/library-merge). Admin only.

import { api, type RequestOptions } from './client';

export interface MergeCheck {
	folder: string;
	books: number;
	/** About how many CWA has already. */
	here: number;
	/** Books whose folder isn't there. */
	missing_files: number;
	bytes: number;
	free: number;
	/** Custom columns CWA's library doesn't have. */
	new_columns: string[];
	/** Custom columns it has as another type, so their values are left out. */
	other_columns: string[];
}

export interface MergeResult {
	books: number;
	added: number;
	/** Books that were here and got formats they lacked. */
	formats: number;
	here: number;
	problems: number;
	first_problems: { title: string; problem: string }[];
	columns: string[];
}

export interface MergeJob {
	state: 'queued' | 'running' | 'cancel_requested' | 'done' | 'failed' | 'dead' | 'cancelled';
	folder: string;
	progress: number | null;
	message: string | null;
	error: string | null;
	result: MergeResult | null;
	finished_at: number | null;
}

const root = '/admin/library-merge';
type Opts = Omit<RequestOptions, 'method'>;

export const libraryMerge = {
	get: (o: Opts = {}) => api.get<{ job: MergeJob | null }>(root, undefined, o),
	check: (folder: string) => api.post<MergeCheck>(`${root}/check`, { folder }),
	start: (body: { folder: string; libraries?: number[]; keep_both: boolean; columns: boolean }) =>
		api.post<{ job: MergeJob }>(root, body),
	stop: () => api.delete<{ job: MergeJob | null }>(root)
};
