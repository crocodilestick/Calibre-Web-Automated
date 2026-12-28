// Write endpoints for one book (cps/api/edit.py, cps/api/actions.py) and uploads.
import { API_ROOT, api } from './client';
import type { BookDetail, ReadStatus } from './types';

/** Fields PATCH /books/:id accepts; send only what changed. */
export interface BookEdit {
	title?: string;
	/** Sort key for the title, e.g. "Hobbit, The". */
	title_sort?: string;
	/** Sort key for the authors, e.g. "Tolkien, J. R. R.". */
	author_sort?: string;
	authors?: string[];
	series?: string | null;
	series_index?: number | null;
	tags?: string[];
	publisher?: string | null;
	/** ISO 639 codes, e.g. "eng". */
	languages?: string[];
	/** 0-10 (half stars), or null to clear. */
	rating?: number | null;
	/** YYYY-MM-DD, or null to clear. */
	pubdate?: string | null;
	/** HTML. */
	description?: string | null;
	/** type -> value; replaces the whole set. */
	identifiers?: Record<string, string>;
	custom_columns?: Record<string, unknown>;
}

export interface UploadResult {
	status: 'queued_for_ingest';
	queued: string[];
	/** Their ids in uploads(), in the same order. */
	ids: string[];
	/** The books stay hidden until an admin approves them. */
	held_for_review: boolean;
}

/** What became of a book you uploaded: cps/services/uploads.py. */
export interface RecentUpload {
	id: string;
	name: string;
	state: 'queued' | 'importing' | 'done' | 'duplicate' | 'held' | 'asked' | 'denied' | 'removed' | 'failed';
	reason: 'ignored' | 'timeout' | 'missing' | 'cancelled' | 'error' | null;
	/** Once you may open it. */
	book: { id: number; title: string } | null;
}

export const edit = {
	/** Your uploads of the last day, newest first. */
	uploads: () => api.get<{ items: RecentUpload[] }>('/uploads'),
	update: (id: number, changes: BookEdit) => api.patch<BookDetail>(`/books/${id}`, changes),
	coverFile(id: number, file: File) {
		const form = new FormData();
		form.append('cover', file);
		return api.post<BookDetail>(`/books/${id}/cover`, form);
	},
	coverUrl: (id: number, url: string) => api.post<BookDetail>(`/books/${id}/cover`, { url }),
	/** The cloth cover with this title and author: its address, and as an image file in a palette colour. Saves nothing. */
	drawnCoverUrl: (id: number, title: string, author: string) =>
		`${API_ROOT}/books/${id}/cover/drawn?${new URLSearchParams({ title, author })}`,
	async drawnCover(id: number, title: string, author: string, color: number): Promise<File> {
		const image = await api.get<Blob>(`/books/${id}/cover/drawn`, { title, author, color }, { blob: true });
		return new File([image], 'cover.jpg', { type: 'image/jpeg' });
	},
	remove: (id: number) => api.delete<void>(`/books/${id}`),
	removeFormat: (id: number, format: string) =>
		api.delete<void>(`/books/${id}/formats/${encodeURIComponent(format)}`),
	setRead: (id: number, status: ReadStatus) =>
		api.post<{ id: number; read_status: ReadStatus; read: boolean }>(`/books/${id}/read`, { status }),
	setArchived: (id: number, archived: boolean) =>
		api.post<{ id: number; archived: boolean }>(`/books/${id}/archive`, { archived })
};

/**
 * Uploads with progress (fetch has no upload progress). Same CSRF token as the
 * client; the caller passes it in so this module stays independent of the cache.
 */
export function uploadFiles(
	files: File[],
	csrf: string,
	onProgress: (fraction: number) => void,
	/** The libraries they go into; undefined for your own. */
	libraries?: number[]
): Promise<UploadResult> {
	return new Promise((resolve, reject) => {
		const form = new FormData();
		files.forEach((f) => form.append('file', f));
		if (libraries) form.append('libraries', libraries.join(','));
		const xhr = new XMLHttpRequest();
		xhr.open('POST', `${API_ROOT}/upload`);
		xhr.setRequestHeader('Accept', 'application/json');
		xhr.setRequestHeader('X-CSRFToken', csrf);
		xhr.withCredentials = true;
		xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
		xhr.onload = () => {
			let body: any = null;
			try {
				body = JSON.parse(xhr.responseText);
			} catch {
				/* non-JSON */
			}
			if (xhr.status >= 200 && xhr.status < 300) resolve(body as UploadResult);
			else
				reject(
					Object.assign(new Error(body?.error?.message ?? `Upload failed (${xhr.status})`), {
						status: xhr.status,
						code: body?.error?.code ?? `http_${xhr.status}`,
						filename: body?.error?.filename as string | undefined,
						ids: (body?.ids ?? []) as string[]
					})
				);
		};
		xhr.onerror = () => reject(Object.assign(new Error('Network error during upload'), { status: 0, code: 'network' }));
		xhr.send(form);
	});
}
