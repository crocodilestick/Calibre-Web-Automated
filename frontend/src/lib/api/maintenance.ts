// One-off admin maintenance actions and diagnostic downloads (/api/v1/admin/maintenance/*).
// Admin only. Downloads are plain links: the browser fetches the attachment with the session cookie.

import { API_ROOT, api } from './client';

export interface MaintenanceMessage {
	message: string;
}

export interface ThumbnailRefresh extends MaintenanceMessage {
	book_count: number;
	task_id: string | null;
}

/** Current logs by name; any other name must be a file in the CWA log archive. */
export type CurrentLogName = 'main' | 'access' | 'convert-library' | 'epub-fixer';

const root = '/admin/maintenance';

export const maintenance = {
	metadataBackup: () => api.post<MaintenanceMessage>(`${root}/metadata-backup`),
	refreshThumbnails: () => api.post<ThumbnailRefresh>(`${root}/thumbnails`),
	reconnectDb: () => api.post<MaintenanceMessage>(`${root}/reconnect-db`),
	invalidateDuplicates: () => api.post<MaintenanceMessage>(`${root}/duplicates-cache`),
	/** Last-resort calibredb restore_database; the server refuses it without the word. */
	restoreCalibreDb: (confirm: string) => api.post<MaintenanceMessage>(`${root}/restore-calibre-db`, { confirm }),
	debugPackUrl: () => `${API_ROOT}${root}/debug`,
	/** The current logs that have a file to download. */
	logs: (o: { fetch?: typeof fetch } = {}) => api.get<{ current: string[] }>(`${root}/logs`, undefined, o),
	logUrl: (name: CurrentLogName | string) => `${API_ROOT}${root}/logs/${encodeURIComponent(name)}`
};
