// KOReader sync setup details (cps/api/koreader.py), any signed-in user.
import { api, API_ROOT } from './client';

type Opts = { fetch?: typeof fetch };

export interface KoreaderSetup {
	/** Whether an admin has turned KOReader sync on in CWA settings. */
	enabled: boolean;
	/** The address to type into the CWA plugin, which adds /kosync itself. */
	server_url: string;
	/** The address to type into any other reading app. */
	sync_url: string;
	/** Whether the user has a sync password; it can't be read back. */
	has_sync_password: boolean;
	/** The account name to sign in with. */
	username: string;
	plugin: {
		/** false while sync is off or the zip is missing from this install. */
		available: boolean;
		url: string | null;
		filename: string;
		folder: string;
	};
	/** What the download can hold besides our plugin, with the plugins each part brings. */
	extras: Record<KoreaderPart, KoreaderAddon[]>;
	/** True for admins, who can turn sync on. */
	can_configure: boolean;
}

/** Bookshelf with Bookends, ZenOS, or the Night Shelf look. */
export type KoreaderPart = 'zenos' | 'bookshelf' | 'look';

/** Someone else's KOReader plugin, in the version CWA was tested with. */
export interface KoreaderAddon {
	name: string;
	version: string;
	folder: string;
	/** Its release on GitHub. */
	page: string;
	/** In bytes. */
	size: number;
}

/** One sync password, used by one device. */
export interface SyncPassword {
	id: number;
	name: string;
	created: string | null;
	last_used: string | null;
	/** The name the app sent with its last sync, e.g. "Readest (Android)". */
	last_device: string | null;
}

/** An app that has synced, by its own name and id. */
export interface SyncedDevice {
	device: string;
	device_id: string | null;
	last_sync: string | null;
	books: number;
}

/** The Send to device shelf and the OPDS address KOReader syncs it from. */
export interface SendToDevice {
	shelf: { id: number; name: string; books: number } | null;
	catalog_url: string;
}

/** One highlight: from KOReader's exporter (as CWA parsed it), an app that syncs, or the web reader. */
export interface Highlight {
	/** Absent for the exporter's, which have none. */
	id?: number;
	color?: string | null;
	/** highlight, underline, strikethrough or squiggly. */
	style?: string | null;
	/** Whether it can be changed here; Kobo and KOReader's exporter keep their own. */
	editable?: boolean;
	chapter: string | null;
	/** The page as KOReader numbered it. */
	page: string | null;
	/** When it was made, device time without a zone. */
	time: string | null;
	text: string;
	note: string | null;
	/** Exact position, when known; in the file asked for (bookHighlights' format). */
	cfi?: string | null;
	/** "KOReader", or the app that sent it. */
	source?: string;
}

/** Where KOReader's exporter sends highlights, and each book it has sent. */
export interface HighlightSync {
	server_url: string;
	/** Server URL for Readest's Grimmory integration (CWA answers it). */
	readest_url: string;
	books: {
		title: string;
		/** null when no single library book matched the title and author. */
		book_id: number | null;
		book_title: string | null;
		highlights: number;
		updated: string | null;
	}[];
}

/** Where KOReader's statistics sync goes, and when each device last used it. */
export interface StatisticsSync {
	server_url: string;
	/** password_id is null for a device signed in with the account's own password. */
	uploads: { password_id: number | null; at: string }[];
}

/** How many highlights the signed-in user has, and in how many books. */
export interface HighlightSummary {
	books: number;
	highlights: number;
}

export type HighlightExportFormat = 'md' | 'csv';

/** A reading device waiting to be paired by QR code. */
export interface PendingPairing {
	/** As shown on the device, e.g. "K7Q4-MX2P". */
	code: string;
	/** The name the device sent, e.g. "Kobo Libra Colour". */
	device: string;
	expires_in: number;
}

export const koreader = {
	highlightSummary: (o: Opts = {}) => api.get<HighlightSummary>('/highlights/summary', undefined, o),
	/** A plain link: the browser downloads the file with the session cookie. One book, or all with no id. */
	highlightExportUrl: (format: HighlightExportFormat, bookId?: number) =>
		`${API_ROOT}${bookId === undefined ? '' : `/books/${bookId}`}/highlights/export?format=${format}`,
	highlightSync: (o: Opts = {}) => api.get<HighlightSync>('/koreader/highlights', undefined, o),
	statisticsSync: (o: Opts = {}) => api.get<StatisticsSync>('/koreader/statistics', undefined, o),
	/** With `format`, each cfi is a place in that file of the book. */
	bookHighlights: (bookId: number, o: Opts = {}, format?: string) =>
		api.get<{ items: Highlight[] }>(`/books/${bookId}/highlights`, format ? { format } : undefined, o),
	sendToDevice: (o: Opts = {}) => api.get<SendToDevice>('/koreader/send-to-device', undefined, o),
	/** Makes the shelf, or answers with the one already there. */
	createSendShelf: () => api.post<SendToDevice>('/koreader/send-to-device'),
	devices: (o: Opts = {}) => api.get<{ passwords: SyncPassword[]; devices: SyncedDevice[] }>('/koreader/devices', undefined, o),
	/** A new password for one device; the only time it is shown. */
	addPassword: (name: string) => api.post<{ password: string; item: SyncPassword }>('/koreader/sync-passwords', { name }),
	renamePassword: (id: number, name: string) => api.patch<SyncPassword>(`/koreader/sync-passwords/${id}`, { name }),
	revokePassword: (id: number) => api.delete<{ has_sync_password: boolean }>(`/koreader/sync-passwords/${id}`),
	/** The device waiting with this code; 404 when none is. */
	pairing: (code: string, o: Opts = {}) =>
		api.get<PendingPairing>(`/koreader/pair/${encodeURIComponent(code)}`, undefined, o),
	/** Approve it: CWA makes the device its own sync password. */
	approvePairing: (code: string, name?: string) =>
		api.post<{ paired: true; item: SyncPassword }>(`/koreader/pair/${encodeURIComponent(code)}`, name ? { name } : {}),
	refusePairing: (code: string) => api.delete<{ refused: true }>(`/koreader/pair/${encodeURIComponent(code)}`),
	setup: (o: Opts = {}) => api.get<KoreaderSetup>('/koreader/setup', undefined, o),
	/** Have the zip ready on the server; `missing` could not be fetched and isn't in it. */
	prepareBundle: (parts: KoreaderPart[]) =>
		api.post<{ url: string; filename: string; missing: KoreaderAddon[] }>('/koreader/bundle', { parts }),
	/** Make or replace the sync password; the only time it is shown. */
	createSyncPassword: () => api.post<{ password: string }>('/koreader/sync-password'),
	removeSyncPassword: () => api.delete<{ has_sync_password: boolean }>('/koreader/sync-password')
};
