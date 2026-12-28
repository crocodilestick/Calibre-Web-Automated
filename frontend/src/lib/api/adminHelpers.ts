// Admin configuration helpers (cps/api/admin_helpers.py): the server-side path chooser,
// OIDC discovery / metadata tests, the LDAP connection test and Google Drive control.

import { api } from './client';

export interface PathEntry {
	name: string;
	fullpath: string;
	type: 'dir' | 'file';
	/** Human size for files ("12 KByte"), '' for directories. */
	size: string;
}

export interface PathListing {
	cwd: string;
	/** '' at the filesystem root. */
	parentdir: string;
	files: PathEntry[];
	/** The file the request named, when ?path= was a file. */
	oldfile: string;
	/** false when the requested path didn't exist and the server's working directory is shown. */
	absolute: boolean;
	error: string | null;
}

export interface ConnectionTest {
	ok: boolean;
	message: string;
	url?: string;
	code?: string;
	status?: number | null;
	issuer?: string | null;
	endpoints?: string[];
	missing?: string[];
	userinfo?: boolean;
}

export interface LdapTest {
	ok: boolean;
	message: string;
	stage: 'bind' | 'search';
	server: string;
	filter?: string;
	sample?: string[];
	truncated?: boolean;
}

export interface GdriveStatus {
	/** Folders at the root of the Drive; filled once Drive is on and authenticated. */
	folders: string[];
	supported: boolean;
	enabled: boolean;
	folder: string;
	error: string | null;
	authenticated: boolean;
	/** Classic /gdrive/authenticate: a browser redirect to Google's consent screen. */
	authenticate_url: string | null;
	watching: boolean;
	/** ms since the epoch. */
	watch_expiration: number | null;
}

/** GET /admin/library/setup: the first library, for a server that has none yet. */
export interface LibrarySetup {
	configured: boolean;
	/** The folder of a library that worked before and went missing; '' on a new server. */
	previous: string;
	suggested: string;
	suggested_has_library: boolean;
	google_drive: boolean;
	google_drive_available: boolean;
}

export const adminHelpers = {
	setup: {
		get: (opts: { fetch?: typeof fetch } = {}) => api.get<LibrarySetup>('/admin/library/setup', undefined, opts),
		/** Opens the library in `path`, or starts an empty one there. */
		save: (path: string, create: boolean) =>
			api.post<LibrarySetup & { warnings: string[] }>('/admin/library/setup', { path, create })
	},
	listPath: (path: string, opts: { folder?: boolean; filter?: string; signal?: AbortSignal } = {}) =>
		api.get<PathListing>(
			'/admin/pathchooser',
			{ path, folder: opts.folder ? 1 : 0, filter: opts.filter },
			{ signal: opts.signal }
		),
	/** Omit url to test the saved generic OIDC server URL. */
	testOidc: (url?: string) => api.post<ConnectionTest>('/admin/test-oidc', { url: url ?? '' }),
	/** Omit url to test the saved generic OIDC metadata URL. */
	testMetadata: (url?: string) => api.post<ConnectionTest>('/admin/test-metadata', { url: url ?? '' }),
	/** Uses the SAVED LDAP settings. */
	testLdap: () => api.post<LdapTest>('/admin/ldap/test'),
	gdrive: {
		status: (opts: { fetch?: typeof fetch } = {}) => api.get<GdriveStatus>('/admin/gdrive', undefined, opts),
		watch: () => api.post<GdriveStatus>('/admin/gdrive/watch'),
		revoke: () => api.delete<GdriveStatus>('/admin/gdrive/watch'),
		/** The database page's "Use Google Drive" box and folder choice. */
		update: (changes: { enabled?: boolean; folder?: string }) => api.put<GdriveStatus>('/admin/gdrive', changes)
	}
};
