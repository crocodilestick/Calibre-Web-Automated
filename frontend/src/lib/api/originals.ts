// The originals folder: books CWA imports copies of and never changes (/api/v1/admin/originals). Admin only.

import { api, type RequestOptions } from './client';
import type { Paged } from './types';

/** "ask": books were already there at first sight and nothing is imported until the admin decides. */
export type OriginalsMode = 'ask' | 'on' | 'paused' | 'new_only';
export type OriginalStatus = 'imported' | 'failed' | 'skipped' | 'same' | 'changed' | 'again';

export interface Originals {
	folder: string;
	/** CWA's own folder below the config folder; false for one the admin set or mounted. */
	built_in: boolean;
	/** Whether CWA can create folders in it. A read-only mount is fine for importing. */
	writable: boolean;
	/** Where to mount a folder of one's own. */
	mount: string;
	/** The ingest folder, where CWA removes each file after import. */
	ingest_folder: string;
	problem: 'missing' | 'unreadable' | 'overlaps' | null;
	/** The CWA folder it shares files with, for "overlaps". */
	problem_folder: string | null;
	/** null until the worker has looked at the folder. */
	mode: OriginalsMode | null;
	found: number | null;
	to_copy: number;
	importing: number;
	unreadable: number;
	blocked: 'no_space' | null;
	/** Unix seconds. */
	scanned_at: number | null;
	counts: Record<OriginalStatus, number>;
	/** PDFs, comics and audiobooks become hard links to their original. */
	hard_links: boolean;
	/** Books that share their disk space with the original so far, and their size. */
	shared: number;
	shared_bytes: number;
}

export interface OriginalFile {
	path: string;
	size: number;
	status: OriginalStatus;
	seen_at: string;
}

const root = '/admin/originals';

export const originals = {
	get: (o?: RequestOptions) => api.get<Originals>(root, undefined, o),
	setMode: (mode: Exclude<OriginalsMode, 'ask'>) => api.patch<Originals>(root, { mode }),
	setHardLinks: (on: boolean) => api.patch<Originals>(root, { hard_links: on }),
	files: (q: { status?: OriginalStatus; q?: string; page?: number; per_page?: number }, o?: RequestOptions) =>
		api.get<Paged<OriginalFile>>(`${root}/files`, q, o),
	importAgain: (path: string) => api.post<Originals>(`${root}/import-again`, { path })
};
