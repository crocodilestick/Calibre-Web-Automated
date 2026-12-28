// Admin and CWA settings endpoints (/api/v1/admin/*, /api/v1/cwa/*). Admin only.

import { API_ROOT, api, buildQuery } from './client';
import type { BookListItem, Paged, SidebarKey, User, UserRoles } from './types';

type Opts = { fetch?: typeof fetch };

export interface AdminUser extends Omit<User, 'libraries'> {
	email: string;
	kindle_mail: string;
	kindle_mail_subject: string;
	default_language: string;
	kobo_only_shelves_sync: boolean;
	/** Also receive other people's public shelves marked for Kobo sync. */
	kobo_sync_public_shelves: boolean;
	allowed_tags: string[];
	denied_tags: string[];
	allowed_column_values: string[];
	denied_column_values: string[];
	/** Sees only its own library and the shared ones in ``libraries``. */
	is_child: boolean;
	/** The shared libraries a child sees, by id. */
	libraries: number[];
	/** Who answers a child's requests, besides administrators. */
	approvers: number[];
	/** A child's uploads wait until one of them says yes. */
	check_uploads: boolean;
	sidebar: Record<SidebarKey | 'recent' | 'detail_random', boolean>;
}

export type UserChanges = Partial<
	Omit<AdminUser, 'id' | 'anonymous' | 'role' | 'sidebar'> & {
		password: string;
		roles: Partial<UserRoles>;
		sidebar: Partial<AdminUser['sidebar']>;
	}
>;

export type ConfigValue = string | number | boolean | null;
export type ConfigGroup = Record<string, ConfigValue>;

export interface BasicConfig {
	server: ConfigGroup;
	logging: ConfigGroup;
	features: ConfigGroup;
	binaries: ConfigGroup;
	security: ConfigGroup;
	ldap: ConfigGroup;
	library: ConfigGroup & { configured: boolean };
	login: { type: 'standard' | 'ldap' | 'oauth'; ldap_available: boolean; oauth_available: boolean };
	oauth: { redirect_host: string; providers: Record<string, unknown>[] };
	/** Custom column pickers per group: field -> options (value 0 is "None"). */
	choices?: Record<string, Record<string, { value: number; label: string }[]>>;
	[group: string]: unknown;
}

export interface ConfigSaveResult {
	config: BasicConfig;
	restart_required: boolean;
	warnings: string[];
}

export interface Domain {
	id: number;
	domain: string;
	allow: boolean;
}

export interface Schedule {
	start_time: number;
	duration: number;
	tasks: Record<'generate_book_covers' | 'metadata_backup' | 'reconnect', boolean>;
	scheduler_available: boolean;
	/** Scheduled tasks waiting or running right now. */
	active_tasks: number;
}

export interface CwaRelease {
	version: string;
	name: string;
	published_at: string | null;
	url: string;
	/** GitHub release notes (Markdown source). */
	notes: string;
	/** The notes rendered and sanitized server-side; safe for {@html}. */
	notes_html: string;
}

export type UpdateState = 'update_available' | 'up_to_date' | 'ahead' | 'unknown_installed' | 'check_failed' | 'checks_off';

export interface UpdateStatus {
	updater_available: boolean;
	state?: UpdateState;
	update_available?: boolean;
	current_version?: string;
	latest_version?: string;
	/** Unix seconds of the last GitHub check, or null before the first. */
	checked_at?: number | null;
	error?: string;
	/** Releases newer than the installed one, newest first. */
	releases?: CwaRelease[];
	releases_url?: string;
	image?: string;
	message?: string;
	status?: Record<string, unknown>;
}

export type CwaSettingValue = string | number | boolean | string[] | null | Record<string, unknown> | unknown[];

export interface CwaSettings {
	settings: Record<string, CwaSettingValue>;
	/** Every field's default value, same shapes as settings. */
	defaults?: Record<string, CwaSettingValue>;
	options: { formats: string[]; ingest_formats?: string[]; target_formats: string[]; automerge: string[]; autoingest: string[] };
	hardcover_token_available: boolean;
	/** Every metadata provider the server knows: rows of the provider hierarchy. */
	metadata_providers?: { id: string; name: string; community?: boolean }[];
	/** The server's time zone name; schedules run in it. */
	server_timezone?: string;
	next_duplicate_scan_run: string | null;
}

export interface ScheduledJob {
	id: number;
	job_type: string;
	title: string | null;
	username: string | null;
	book_id: number | null;
	user_id: number | null;
	run_at_utc: string | null;
	state: string;
}

export interface ScheduledJobs {
	items: ScheduledJob[];
	duplicate_scan: { next_run: string | null; debounce_pending: boolean; running: boolean };
}

export interface RunStatus {
	state: 'idle' | 'running' | 'finished' | 'cancelled';
	progress: unknown;
	log: string[];
	truncated: boolean;
	size_bytes: number;
}

export type CwaRun = 'convert-library' | 'epub-fixer';

export const admin = {
	users: {
		list: (query: { q?: string; page?: number } = {}, o: Opts = {}) =>
			api.get<Paged<AdminUser>>('/admin/users', query, o),
		get: (id: number, o: Opts = {}) => api.get<AdminUser>(`/admin/users/${id}`, undefined, o),
		create: (body: UserChanges & { name: string; email: string; password: string }) =>
			api.post<AdminUser>('/admin/users', body),
		update: (id: number, body: UserChanges) => api.patch<AdminUser>(`/admin/users/${id}`, body),
		remove: (id: number) => api.delete<void>(`/admin/users/${id}`),
		resetPassword: (id: number) => api.post<{ reset: boolean; user: string }>(`/admin/users/${id}/reset-password`),
		koboSyncReset: (id: number) => api.post<{ deleted: number }>(`/admin/users/${id}/kobo-sync-reset`)
	},
	tools: (o: Opts = {}) => api.get<DetectedTools>('/admin/tools', undefined, o),
	config: {
		get: (o: Opts = {}) => api.get<BasicConfig>('/admin/config', undefined, o),
		update: (body: Record<string, Record<string, ConfigValue>>) => api.patch<ConfigSaveResult>('/admin/config', body)
	},
	domains: {
		list: (o: Opts = {}) => api.get<{ allowed: Domain[]; denied: Domain[] }>('/admin/domains', undefined, o),
		add: (domain: string, allow: boolean) => api.post<Domain>('/admin/domains', { domain, allow }),
		update: (id: number, domain: string) => api.patch<Domain>(`/admin/domains/${id}`, { domain }),
		remove: (id: number) => api.delete<void>(`/admin/domains/${id}`)
	},
	schedule: {
		get: (o: Opts = {}) => api.get<Schedule>('/admin/schedule', undefined, o),
		update: (body: Partial<Pick<Schedule, 'start_time' | 'duration' | 'tasks'>>) => api.patch<Schedule>('/admin/schedule', body)
	},
	update: {
		check: (o: Opts = {}, force = false) => api.get<UpdateStatus>('/admin/update', force ? { force: 1 } : undefined, o),
		/** What the daily check found, without asking anybody. */
		notice: () => api.get<UpdateStatus>('/admin/update', { notice: 1 })
	}
};

export const cwa = {
	settings: {
		get: (o: Opts = {}) => api.get<CwaSettings>('/cwa/settings', undefined, o),
		update: (body: Record<string, CwaSettingValue>) => api.patch<CwaSettings>('/cwa/settings', body),
		reset: () => api.post<CwaSettings>('/cwa/settings/reset')
	},
	jobs: {
		list: (o: Opts = {}) => api.get<ScheduledJobs>('/cwa/scheduled-jobs', undefined, o),
		cancel: (id: number) => api.post<ScheduledJob>(`/cwa/scheduled-jobs/${id}/cancel`)
	},
	runs: {
		status: (run: CwaRun, o: Opts = {}) => api.get<RunStatus>(`/cwa/${run}/status`, { lines: 40 }, o),
		start: (run: CwaRun) => api.post<unknown>(`/cwa/${run}`),
		cancel: (run: CwaRun) => api.post<unknown>(`/cwa/${run}/cancel`)
	}
};

// ---------------------------------------------------------------------------
// Duplicates, mail, logs, server, CWA stats/status, view defaults
// ---------------------------------------------------------------------------

export interface DuplicateGroup {
	group_hash: string;
	title: string;
	author: string;
	count: number;
	/** Why CWA won't resolve this group on its own, or null. */
	doubt: 'loose_criteria' | 'unknown_author' | 'unknown_language' | 'other_series' | 'comic_and_text' | 'other_edition' | null;
	/** format_origins: FORMAT -> the format CWA converted it from on import. */
	books: (BookListItem & { format_origins?: Record<string, string> })[];
}

export interface DuplicateList extends Paged<DuplicateGroup> {
	needs_full_scan: boolean;
	scan_running: boolean;
	next_scan_run: string | null;
	/** The saved "which copy to keep", and whether CWA resolves by it after each scan. */
	strategy: DuplicateStrategy;
	auto_resolve: boolean;
	/** Groups this person marked "Not a duplicate". */
	dismissed: { group_hash: string; title: string; author: string }[];
	/** What resolving deleted lately, newest first. */
	removed: DuplicateRemoval[];
	removed_total: number;
}

export interface DuplicateRemoval {
	id: number;
	title: string;
	author: string;
	date: string;
	kept_id: number;
	deleted: number;
	automatic: boolean;
	/** The folder with the copies still to restore, or null when there is none. */
	backup: string | null;
	/** Ids of the copies put back. */
	restored: number[];
}

export type DuplicateStrategy =
	| 'newest'
	| 'oldest'
	| 'merge'
	| 'highest_quality_format'
	| 'most_metadata'
	| 'largest_file_size';

export interface DuplicatePreview {
	group_hash: string;
	title: string;
	author: string;
	kept_book_id: number;
	kept_book_timestamp: string;
	kept_book_formats: string[];
	deleted_book_ids: number[];
	deleted_books_info: { id: number; timestamp: string; formats: string[] }[];
}

export interface DuplicateResolveResult {
	success: boolean;
	dry_run: boolean;
	resolved_count: number;
	deleted_count: number;
	kept_count: number;
	errors: string[];
	preview: DuplicatePreview[];
}

export interface MailSettings {
	server_type: 'smtp' | 'gmail';
	server: string | null;
	port: number | null;
	/** 0 none, 1 STARTTLS, 2 SSL/TLS */
	encryption: 0 | 1 | 2;
	login: string | null;
	password_set: boolean;
	from: string | null;
	max_size_mb: number;
	gmail_authorized: boolean;
	gmail_available: boolean;
	configured: boolean;
	/** Title written into books sent by email; '' sends the plain title. */
	send_title_template: string;
	send_title_fields: string[];
	/** calibre's ebook-meta as the server resolves it; '' = not found, titles stay unchanged. */
	ebook_meta_path: string;
}

/** calibre, Kepubify and unar/unrar as the server finds them right now (never configured). */
export interface DetectedTool {
	key: 'calibre' | 'kepubify' | 'rar';
	label: string;
	path: string;
	found: boolean;
	version: string | null;
	used_for: string;
}

export interface DetectedTools {
	tools: DetectedTool[];
	calibre_dir: string;
	pip_install: boolean;
	overrides: string[];
	/** Overrides set in the server's environment, name to value. */
	overrides_set: Record<string, string>;
}

export interface SendTitlePreview {
	template: string;
	samples: { id: number; title: string; sent: string }[];
}

export type MailChanges = Partial<{
	server_type: 'smtp' | 'gmail';
	server: string;
	port: number;
	encryption: 0 | 1 | 2;
	login: string;
	password: string;
	from: string;
	max_size_mb: number;
	revoke_gmail: boolean;
	send_title_template: string;
}>;

export interface ServerLog {
	name: 'main' | 'access';
	enabled: boolean;
	/** "memory": the main log streams to the container output; these are the lines kept since start. */
	source: 'file' | 'memory';
	capacity?: number;
	lines: string[];
	truncated: boolean;
}

export interface CwaLogEntry {
	name: string;
	kind: 'current' | 'archive';
	size_bytes: number;
	modified: string;
}

export interface CwaLog {
	name: string;
	lines: string[];
	truncated: boolean;
	size_bytes: number;
}

export interface ServerInfo {
	versions: Record<string, string>;
	packages: { calibre_web_automated: string; kepubify: string; calibre: string };
	stats: { books: number; authors: number; categories: number; series: number; users: number };
	features: Record<string, boolean>;
	library_dir: string | null;
}

export interface LdapImportResult {
	imported: number;
	skipped: number;
	failures: { user: string; message: string }[];
}

export interface CwaStatsSummary {
	totals: Record<string, number>;
	tabs: string[];
	csv_tabs: string[];
}

export type StatsRange = {
	days?: number | 'all';
	start_date?: string;
	end_date?: string;
	user_id?: number;
};

/** Dashboard tabs (activity, library, api, system) answer a bag of named datasets; history tabs are paged rows. */
export type CwaStatsTab = Record<string, unknown> & {
	tab: string;
	columns?: string[];
	items?: Record<string, unknown>[];
	page?: number;
	pages?: number;
	total?: number;
	active_users?: { id: number; name: string }[];
};

export interface CwaStatus {
	services: {
		ok: boolean;
		code: number | null;
		ingest: boolean | null;
		metadata_change_detector: boolean | null;
		message: string;
		/** 'worker' = the job worker (default), 'legacy' = CWA_AUTOMATION=legacy s6 services. */
		mode?: 'worker' | 'legacy' | null;
		worker?: {
			alive: boolean;
			starting?: boolean;
			pid?: number | null;
			started_at?: number | null;
			jobs_done?: number | null;
			services?: string[];
			last_seen?: number | null;
		} | null;
	};
	ingest: Record<string, unknown> & { retry_queue_size?: number };
	convert_library: string;
	epub_fixer: string;
	duplicate_scan_running: boolean;
}

export interface ViewConfig {
	view: {
		title: string;
		books_per_page: number;
		random_books: number;
		authors_max: number;
		theme: number;
		columns_to_ignore: string;
		read_column: number;
		restricted_column: number;
		subtitle_column: number;
		title_regex: string;
	};
	new_user_defaults: {
		roles: Record<string, boolean>;
		sidebar: Record<string, boolean>;
		locale: string;
		default_language: string;
		allowed_tags: string[];
		denied_tags: string[];
		allowed_column_values: string[];
		denied_column_values: string[];
	};
	choices: {
		read_columns: { id: number; name: string }[];
		restricted_columns: { id: number; name: string }[];
		subtitle_columns: { id: number; name: string }[];
		locales: string[];
		languages: { code: string; name: string }[];
	};
}

export type ViewConfigChanges = {
	view?: Partial<ViewConfig['view']>;
	new_user_defaults?: Partial<ViewConfig['new_user_defaults']>;
};

export const duplicates = {
	list: (query: { page?: number } = {}, o: Opts = {}) => api.get<DuplicateList>('/duplicates', query, o),
	scan: () => api.post<{ queued: boolean; already_running: boolean; task_id?: string }>('/duplicates/scan'),
	resolve: (body: { strategy: DuplicateStrategy; dry_run: boolean; group_hashes?: string[] }) =>
		api.post<DuplicateResolveResult>('/duplicates/resolve', body),
	dismiss: (hash: string) =>
		api.post<{ group_hash: string; dismissed: true; already_dismissed: boolean; count: number }>(
			`/duplicates/${hash}/dismiss`
		),
	removed: (limit: number) => api.get<{ items: DuplicateRemoval[]; total: number }>('/duplicates/removed', { limit }),
	/** Puts the copies a resolution deleted back as new books, marked "Not a duplicate". */
	restore: (id: number) => api.post<{ restored: number[] }>(`/duplicates/removed/${id}/restore`),
	undismiss: (hash: string) =>
		api.delete<{ group_hash: string; dismissed: false; was_dismissed: boolean; count: number }>(
			`/duplicates/${hash}/dismiss`
		)
};

export interface CalibreSetup {
	available: boolean;
	status?: {
		found: boolean;
		path: string | null;
		version: string | null;
		installed_by_cwa: boolean;
		install_dir: string;
		pinned_version: string;
	};
	machine?: {
		ok: boolean;
		arch: string | null;
		machine: string;
		glibc: string | null;
		kernel: string;
		problems: string[];
		notes: string[];
		version: string;
	};
	needs_calibre?: string[];
	job?: {
		id: number;
		state: string;
		progress: number | null;
		message: string | null;
		error: string | null;
		result: { version: string; path: string } | null;
		created_at: number;
		finished_at: number | null;
	} | null;
}

export interface CommunityProvider {
	id: string;
	name: string;
	description: string;
	languages: string[];
	regions: string[];
	author: string;
	homepage: string;
	version: string;
	installed: boolean;
	installed_version: string | null;
	update_available: boolean;
	broken: boolean;
	broken_reason: string;
	/** Why it is no longer needed, e.g. CWA does this itself now. Only installed ones are listed. */
	retired: string;
	/** Why it can't be installed on this CWA, or null. */
	incompatible: string | null;
	/** False for a file installed by hand or since taken out of the community list. */
	listed: boolean;
}

export interface CommunityProviders {
	index_url: string;
	folder: string;
	/** Set when the community list couldn't be read; installed providers still show. */
	error: string | null;
	providers: CommunityProvider[];
}

export const communityProviders = {
	get: (refresh = false, o: Opts = {}) =>
		api.get<CommunityProviders>('/admin/metadata/community', refresh ? { refresh: '1' } : undefined, o),
	install: (id: string) => api.post<CommunityProviders>('/admin/metadata/community/install', { id }),
	remove: (id: string) => api.post<CommunityProviders>('/admin/metadata/community/remove', { id })
};

export interface CalibrePlugin {
	name: string;
	version: string;
	author: string;
	description: string;
	kind: string;
	enabled: boolean;
	file_types: string[];
	/** What it does inside CWA; empty for plugins that only add to calibre's desktop window. */
	runs: ('import' | 'convert' | 'added' | 'input' | 'output' | 'metadata')[];
	customization: string;
	customization_help: string | null;
	/** What CWA itself uses a plugin made for calibre's window for. */
	feature: string | null;
	/** Its settings window needs calibre's desktop app. */
	desktop_settings: boolean;
	/** Why calibre doesn't load it. */
	error: string | null;
}

export interface CalibrePlugins {
	available: boolean;
	folder: string;
	upload_allowed: boolean;
	plugins: CalibrePlugin[];
	problems: { file: string; error: string }[];
	notice: string | null;
	error: string | null;
	/** Files that failed to import because no plugin could read them. */
	waiting: { file: string; readable: boolean }[];
	/** Installed plugins with a newer version in calibre's list, as last fetched. */
	updates: Record<string, string>;
	added: string[];
	settings_files: number;
	retried?: string[];
}

/** One plugin in calibre's own catalogue. */
export interface CataloguePlugin {
	name: string;
	/** What the list calls it; mostly the same as its name. */
	title: string;
	version: string;
	author: string;
	description: string;
	/** Day of its last release, YYYY-MM-DD. */
	updated: string;
	size: number;
	link: string;
	works: boolean;
	/** Why it would do nothing in CWA. */
	why_not: string;
	/** It works here, needs Calibre's desktop app, does what CWA does itself, or has a reason of its own. */
	group: 'works' | 'desktop' | 'covered' | 'other';
	/** What to know before installing it. */
	note: string;
}

export interface PluginCatalogue {
	plugins: CataloguePlugin[];
	fetched: number;
	/** Set when the list couldn't be refreshed and an older copy is shown. */
	error: string | null;
}

export const calibrePlugins = {
	get: (refresh = false, o: Opts = {}) =>
		api.get<CalibrePlugins>('/admin/calibre/plugins', refresh ? { refresh: '1' } : undefined, o),
	install(files: File[]) {
		const form = new FormData();
		for (const f of files) form.append('file', f);
		return api.post<CalibrePlugins>('/admin/calibre/plugins', form);
	},
	update: (name: string, change: { enabled?: boolean; customization?: string }) =>
		api.post<CalibrePlugins>('/admin/calibre/plugins/update', { name, ...change }),
	remove: (name: string) => api.post<CalibrePlugins>('/admin/calibre/plugins/remove', { name }),
	retry: () => api.post<CalibrePlugins>('/admin/calibre/plugins/retry'),
	catalogue: (refresh = false, o: Opts = {}) =>
		api.get<PluginCatalogue>('/admin/calibre/plugins/catalogue', refresh ? { refresh: '1' } : undefined, o),
	/** Install or update a plugin from calibre's list. */
	download: (name: string) => api.post<CalibrePlugins>('/admin/calibre/plugins/catalogue/install', { name })
};

/** The run over existing books that lack something (Settings > Metadata). */
export interface MetadataGaps {
	/** The background worker is there to do it. */
	available: boolean;
	/** Books that lack one of the ticked fields and were not looked up lately. */
	waiting: number;
	run: null | { running: boolean; stopping: boolean; state: string; total: number; tried: number; filled: number };
}

export const metadataGaps = {
	get: (o: Opts = {}) => api.get<MetadataGaps>('/admin/metadata/gaps', undefined, o),
	start: () => api.post<MetadataGaps>('/admin/metadata/gaps'),
	stop: () => api.delete<MetadataGaps>('/admin/metadata/gaps')
};

export interface GmailSignIn {
	authorized: boolean;
	email?: string;
	/** Google's consent page, when a person has to approve first. */
	consent_url?: string;
	mail: MailSettings;
}

/** Books whose library metadata is another book's, told by comparing with the book file. */
export type RepairReason = 'author' | 'folder' | 'original' | 'title' | 'match';
export type RepairValue = string | string[] | Record<string, string> | { name: string; index: string } | null;
export interface RepairItem {
	book_id: number;
	title: string;
	authors: string[];
	/** The cover it has now; repairs don't touch it unless asked. */
	cover_url: string | null;
	reasons: RepairReason[];
	changes: { field: string; now: RepairValue; after: RepairValue }[];
}
export interface RepairScan {
	/** Automatic duplicate removal is on, and may take repaired second copies. */
	removes_duplicates: boolean;
	items: RepairItem[];
	checked: number;
	/** Books without an EPUB that can be read. */
	unreadable: number;
	/** Books that differ, but were marked as correct. */
	kept: number;
	total: number;
	/** Where to go on, null at the end. */
	next: number | null;
}

export const metadataRepair = {
	scan: (after = 0) => api.get<RepairScan>('/admin/metadata/repair', { after }),
	/** At most 50 books at a time. `covers`: those of them that get a new cover in the lookup. */
	run: (ids: number[], lookup: boolean, covers: number[] = []) =>
		api.post<{ done: number[]; failed: { id: number; message: string }[]; looking_up: boolean }>('/admin/metadata/repair', { ids, lookup, covers }),
	/** Leave a book off the list while its title and authors stay as they are. */
	keep: (id: number) => api.post<{ kept: number }>('/admin/metadata/repair/kept', { id }),
	/** List kept books again: one, or all of them. */
	unkeep: (id?: number) => api.delete<{ kept: number }>(`/admin/metadata/repair/kept${id ? `?id=${id}` : ''}`)
};

export const adminServer = {
	calibre: {
		get: (o: Opts = {}) => api.get<CalibreSetup>('/admin/calibre', undefined, o),
		install: (force = false) => api.post<CalibreSetup>('/admin/calibre/install', { force })
	},
	mail: {
		get: (o: Opts = {}) => api.get<MailSettings>('/admin/mail', undefined, o),
		update: (body: MailChanges) => api.patch<MailSettings>('/admin/mail', body),
		test: () => api.post<{ queued: boolean; recipient: string }>('/admin/mail/test'),
		titlePreview: (template: string) => api.post<SendTitlePreview>('/admin/mail/title-preview', { template }),
		/** Refreshes the stored sign-in; without one, answers with Google's consent page to open. */
		gmailAuthorize: () =>
			api.post<GmailSignIn>('/admin/mail/gmail/authorize'),
		/** `address`: where Google sent the browser after the approval (http://localhost/?...). */
		gmailFinish: (address: string) => api.post<GmailSignIn>('/admin/mail/gmail/finish', { address })
	},
	logs: (name: 'main' | 'access', lines = 200, o: Opts = {}) =>
		api.get<ServerLog>('/admin/logs', { name, lines }, o),
	info: (o: Opts = {}) => api.get<ServerInfo>('/admin/info', undefined, o),
	restart: () => api.post<{ status: 'restarting' | 'shutting_down' }>('/admin/restart'),
	shutdown: () => api.post<{ status: 'restarting' | 'shutting_down' }>('/admin/shutdown'),
	ldapImport: () => api.post<LdapImportResult>('/admin/ldap/import'),
	viewConfig: {
		get: (o: Opts = {}) => api.get<ViewConfig>('/admin/view-config', undefined, o),
		update: (body: ViewConfigChanges) => api.patch<ViewConfig>('/admin/view-config', body)
	}
};

export const cwaInfo = {
	logs: (o: Opts = {}) => api.get<{ items: CwaLogEntry[] }>('/cwa/logs', undefined, o),
	log: (name: string, lines = 200, o: Opts = {}) => api.get<CwaLog>('/cwa/logs', { name, lines }, o),
	stats: (o: Opts = {}) => api.get<CwaStatsSummary>('/cwa/stats', undefined, o),
	statsTab: (tab: string, query: StatsRange & { page?: number; per_page?: number } = {}, o: Opts = {}) =>
		api.get<CwaStatsTab>(`/cwa/stats/${encodeURIComponent(tab)}`, query, o),
	/** A plain link (the browser downloads the attachment with the session cookie). */
	statsCsvUrl: (tab: string, query: StatsRange = {}) =>
		`${API_ROOT}/cwa/stats/${encodeURIComponent(tab)}.csv${buildQuery(query)}`,
	status: (o: Opts = {}) => api.get<CwaStatus>('/cwa/status', undefined, o),
	statsDebug: (o: Opts = {}) => api.get<CwaStatsDebug>('/cwa/stats-debug', undefined, o)
};

/** Classic /cwa-stats-debug: why stats might look wrong. */
export interface CwaStatsDebug {
	event_counts: { event_type: string; total: number; with_extra_data: number }[];
	json_stats: { valid_in_sample: number; invalid_in_sample: number; sample_size: number };
	sample_records: {
		timestamp: string;
		user: string | null;
		event: string;
		item: string | null;
		raw_extra_data: string | null;
		is_valid_json: boolean;
		parsed_data: unknown;
		parse_error: string | null;
	}[];
}

// Sign-in settings (part of PATCH /admin/config): login type, LDAP and OAuth providers.
// Secrets come back only as `<name>_set`; an empty or missing secret keeps the stored one.

export type LoginType = 'standard' | 'ldap' | 'oauth';

export interface OAuthProviderConfig {
	id: number;
	provider: 'github' | 'google' | 'generic' | string;
	active: boolean;
	client_id: string | null;
	client_secret_set: boolean;
	// Generic OpenID Connect only:
	metadata_url?: string | null;
	server_url?: string | null;
	auth_url?: string | null;
	token_url?: string | null;
	userinfo_url?: string | null;
	scope?: string | null;
	username_mapper?: string | null;
	email_mapper?: string | null;
	login_button?: string | null;
	admin_group?: string | null;
}

export type OAuthProviderChanges = Partial<Record<Exclude<keyof OAuthProviderConfig, 'id' | 'provider' | 'active' | 'client_secret_set'> | 'client_secret', string>>;

export interface SignInChanges {
	login?: { type: LoginType };
	ldap?: Record<string, ConfigValue>;
	security?: { oauth_group_admin_management: boolean };
	oauth?: { redirect_host?: string; providers?: Record<string, OAuthProviderChanges> };
}

export const signInConfig = {
	update: (body: SignInChanges) => api.patch<ConfigSaveResult>('/admin/config', body)
};

// --- User table bulk administration (classic /admin/usertable) ---

export type UserSortColumn =
	| 'id'
	| 'name'
	| 'email'
	| 'kindle_mail'
	| 'locale'
	| 'default_language'
	| 'role'
	| 'kobo_only_shelves_sync';

export type UserListQuery = {
	q?: string;
	page?: number;
	per_page?: number;
	sort?: UserSortColumn;
	order?: 'asc' | 'desc';
};

export interface UserTableOptions {
	locales: string[];
	/** Starts with { code: 'all' }. */
	languages: { code: string; name: string }[];
	tags: string[];
	restricted_column: boolean;
	column_values: string[];
	libraries: { id: number; name: string }[];
	/** Who can answer a child's requests. */
	adults: { id: number; name: string }[];
	kobo_support: boolean;
	roles: string[];
	sidebar: string[];
	sort_columns: UserSortColumn[];
	current_user_id: number;
}

/** A full list replaces the restriction; add/remove edits each user's own list. */
export type RestrictionChange = string[] | { add?: string[]; remove?: string[] };

export interface BulkUserChanges {
	roles?: Partial<UserRoles>;
	sidebar?: Partial<AdminUser['sidebar']>;
	locale?: string;
	default_language?: string;
	kobo_only_shelves_sync?: boolean;
	kobo_sync_public_shelves?: boolean;
	is_child?: boolean;
	check_uploads?: boolean;
	/** The shared libraries children see. */
	libraries?: number[];
	allowed_tags?: RestrictionChange;
	denied_tags?: RestrictionChange;
	allowed_column_values?: RestrictionChange;
	denied_column_values?: RestrictionChange;
}

export interface BulkDeleteResult {
	deleted: number[];
	errors: { id: number; name: string | null; code: string; message: string }[];
}

export const adminUserTable = {
	list: (query: UserListQuery = {}, o: Opts = {}) => api.get<Paged<AdminUser>>('/admin/users', query, o),
	options: (o: Opts = {}) => api.get<UserTableOptions>('/admin/users/options', undefined, o),
	columns: (o: Opts = {}) => api.get<{ columns: Record<string, boolean> }>('/admin/users/table-settings', undefined, o),
	saveColumns: (columns: Record<string, boolean>) =>
		api.put<{ columns: Record<string, boolean> }>('/admin/users/table-settings', { columns }),
	/** All selected users change or none do; the error names the user that was refused. */
	bulkUpdate: (user_ids: number[], changes: BulkUserChanges) =>
		api.post<{ updated: number; items: AdminUser[] }>('/admin/users/bulk', { user_ids, changes }),
	/** Deletes each user on its own; refusals (yourself, Guest, last admin) come back in errors. */
	bulkDelete: (user_ids: number[]) => api.post<BulkDeleteResult>('/admin/users/bulk-delete', { user_ids })
};

export interface ProviderSettingField {
	key: string;
	label: string;
	type: 'text' | 'password' | 'bool' | 'choice' | 'number';
	help: string;
	required: boolean;
	recommended: boolean;
	placeholder: string;
	default: unknown;
	choices?: [string, string][];
	/** Environment variable used while nothing is saved (built-in providers). */
	env?: string;
	/** Nothing saved, the environment variable is in use. */
	from_env: boolean;
	/** Passwords never come back: null, with is_set saying whether one is saved. */
	value: string | number | boolean | null;
	is_set?: boolean;
}

export interface ProviderSettings {
	id: string;
	name: string;
	help: string;
	link: string;
	fields: ProviderSettingField[];
	setup: 'missing' | 'recommended' | null;
}

export interface ProviderTestResult {
	ok: boolean;
	count: number | null;
	seconds: number | null;
	message: string;
}

export const providerSettings = {
	get: (id: string, o: Opts = {}) =>
		api.get<ProviderSettings>(`/admin/metadata/providers/${encodeURIComponent(id)}/settings`, undefined, o),
	/** A password left out keeps the saved one; null clears a field. */
	save: (id: string, values: Record<string, unknown>) =>
		api.put<ProviderSettings>(`/admin/metadata/providers/${encodeURIComponent(id)}/settings`, { values }),
	/** One real search, using values typed but not saved yet. */
	test: (id: string, values: Record<string, unknown> = {}) =>
		api.post<ProviderTestResult>(`/admin/metadata/providers/${encodeURIComponent(id)}/test`, { values })
};
