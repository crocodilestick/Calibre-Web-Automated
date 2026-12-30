// Response shapes of the /api/v1 JSON API (cps/api/*). Keep in sync with
// cps/api/serializers.py; field names follow the server exactly.

import type { RatingSummary } from './readerReviews';

export type ReadStatus = 'unread' | 'in_progress' | 'finished';

export interface ApiErrorBody {
	error: { code: string; message: string };
}

export interface Paged<T> {
	items: T[];
	page: number;
	per_page: number;
	total: number;
	pages: number;
}

/** Paged lists that also echo the sort they were answered with. */
export interface SortedPaged<T> extends Paged<T> {
	sort: string;
}

export interface UserRoles {
	admin: boolean;
	upload: boolean;
	edit: boolean;
	download: boolean;
	delete_books: boolean;
	edit_shelfs: boolean;
	viewer: boolean;
	passwd: boolean;
}

export type SidebarKey =
	| 'author'
	| 'series'
	| 'category'
	| 'publisher'
	| 'language'
	| 'rating'
	| 'format'
	| 'hot'
	| 'random'
	| 'best_rated'
	| 'read_and_unread'
	| 'archived'
	| 'download'
	| 'list'
	| 'duplicates';

export interface LibraryChoice {
	id: number;
	name: string;
	icon: string | null;
	/** Yours, a shared one, or somebody else's. */
	kind: 'own' | 'shared' | 'person';
	is_private: boolean;
	/** You may add and remove books without asking anybody. */
	can_change: boolean;
}

/** A library you can put a book into. */
export interface LibraryTarget extends LibraryChoice {
	/** Its owner gets an offer first. */
	asks: boolean;
}

export interface User {
	id: number;
	name: string;
	locale: string;
	anonymous: boolean;
	role: UserRoles;
	sidebar: Record<SidebarKey, boolean>;
	/** The user's sidebar section order; always lists every section. */
	sidebar_order: SidebarSection[];
	/** What the sidebar shows when something waits in Review or Duplicates; "count" is the default. */
	sidebar_notices?: 'count' | 'dot' | 'off';
	/** Announced next books in their series that they haven't seen yet. */
	series_news?: number;
	/** The user's night ground (Profile > Appearance); "night" is the default. */
	theme_palette?: 'night' | 'ink' | 'amethyst' | 'ember' | 'garnet' | 'oxblood' | 'walnut' | 'ebony';
	/** How an unsaved cover floats on the book edit page (lib/book/cover-fx.ts); "scry" is the default. */
	cover_preview_fx?: 'scry' | 'wane' | 'mist' | 'mist_wane' | 'echo' | 'off';
	features?: Features;
	/** A child's account: it sees only its own library and the ones ticked for it. */
	is_child?: boolean;
	/** Libraries the top bar offers; empty when there is nothing to choose. */
	libraries?: LibraryChoice[];
	/** The library shown when nothing is chosen: your own, or null for every book. */
	default_library?: number | null;
	library_targets?: LibraryTarget[];
	/** Books other people put forward for your library. */
	library_offers?: number;
	/** What children asked for and you can answer. */
	child_requests?: number;
	/** What children uploaded and you are to look at first. */
	child_uploads?: number;
	/** A child whose uploads wait for a grown-up. */
	uploads_checked?: boolean;
	/** Custom columns usable in magic shelf rules. */
	custom_columns?: { id: number; name: string; datatype: string; is_multiple: boolean; enum_values?: string[] }[];
	/** The page the app opens on ("books", "browse/series", "lists/hot"...). #381 */
	home_page?: string;
	/** The sidebar's request button (#1297): the admin's own link, else the app's request page
	 * (internal: a page of the app) for users who may request, else null. */
	request_link?: { url: string; label: string; internal?: boolean } | null;
}

/** Server features the client shows or hides controls for (cps/api/serializers.serialize_features). */
export interface Features {
	/** Kobo sync is available and on. */
	kobo_sync: boolean;
	/** ...and magic shelves sync to Kobo too (CWA settings). */
	kobo_magic_shelves: boolean;
	/** The library has calibre 9 page counts: page sorts and the Pages rule work. */
	page_counts?: boolean;
	/** Books can be marked as being read; a Calibre read column only knows read and unread. */
	reading_status?: boolean;
	/** This user may search download sources and request books from them. */
	download_sources?: boolean;
	/** This user may ask an admin for a book by title. */
	book_requests?: boolean;
	/** May wait for books that aren't out yet. */
	upcoming?: boolean;
	/** May add web stories from a link: the FanFicFare plugin is on and this user may upload. */
	web_stories?: boolean;
	/** Ask people reading a translation to help correct it. */
	translation_notices?: boolean;
	/** An admin who wants to hear about new CWA versions. */
	update_notices?: boolean;
	/** False for a child's account: Duplicates and the Metadata manager are closed. */
	whole_library?: boolean;
}

export type SidebarSection = 'browse' | 'reading' | 'shelves' | 'magic_shelves' | 'account';

export interface OAuthProvider {
	id: number;
	/** github, google or generic (OpenID Connect). */
	name: string;
	/** Button text: "Google", "GitHub" or the admin's OpenID Connect button name. */
	label: string;
	/** Starts the provider's flow; append ?next=/<page> to come back to the app. */
	login_url: string;
}

export interface AuthNotice {
	kind: 'error' | 'info';
	message: string;
}

export interface AuthConfig {
	login_type: 'standard' | 'ldap' | 'oauth';
	standard_login: boolean;
	oauth_providers: OAuthProvider[];
	/** Session cookies are Secure, so signing in over plain http:// can't work. */
	https_only?: boolean;
	/** The public https:// address, when an admin set the OAuth redirect host. */
	https_url?: string | null;
	registration: boolean;
	password_reset: boolean;
	remote_login: boolean;
	anonymous_browsing: boolean;
	/** Set when this host sends signed-out visitors straight to SSO; given once per session. */
	auto_login_url?: string | null;
}

export interface BookListItem {
	id: number;
	title: string;
	authors: string[];
	series: string | null;
	series_id: number | null;
	series_index: number | null;
	cover_url: string | null;
	cover_srcset: string | null;
	formats: string[];
	date_added: string | null;
	last_modified: string | null;
	read: boolean;
	read_status: ReadStatus;
	archived: boolean;
	/** calibre 9's page count; null when uncounted or the library predates it. */
	pages?: number | null;
	/** How far the user is into the book (0-100), from Kobo, KOSync or the web reader; null when unknown. */
	progress?: number | null;
	/** In your own library; only told in lists that show more than that. */
	mine?: boolean;
}

export interface NamedRef<Id = number> {
	id: Id;
	name: string;
}

export interface Identifier {
	type: string;
	val: string;
	url: string | null;
	label: string;
}

export interface BookFormat {
	format: string;
	size_bytes: number | null;
	download_url: string;
	read_url: string;
	/** The format CWA converted this file from on import, if it did. */
	converted_from?: string | null;
	/** ACSM or KFX with an installed calibre plugin that can convert it. */
	plugin_reads?: boolean;
}

export interface CustomColumnValue {
	value: unknown;
	extra?: number | null;
	value_html?: string;
}

export interface CustomColumn {
	id: number;
	label: string;
	name: string;
	datatype: string;
	is_multiple: boolean;
	values: CustomColumnValue[];
}

export interface EditableColumn {
	id: number;
	key: string;
	label: string;
	datatype: string;
	is_multiple: boolean;
	enum_values?: string[];
	/** Ratings are 0-10, dates YYYY-MM-DD. */
	value: string | number | boolean | string[] | null;
}

export interface BookDetail {
	id: number;
	/** The libraries with this book, of those you may know about. */
	in_libraries: LibraryChoice[];
	added_by: string | null;
	title: string;
	title_sort?: string | null;
	author_sort?: string | null;
	/** Plain text of the subtitle column chosen in View defaults, or null. */
	subtitle?: string | null;
	/** Id of the custom column shown as `subtitle`, or null. */
	subtitle_column?: number | null;
	authors: NamedRef[];
	series: NamedRef | null;
	series_index: number | null;
	/** Calibre's 0-10 scale (half stars), or null when unrated. */
	rating: number | null;
	/** What the people who use this CWA gave it. */
	reviews: RatingSummary;
	cover_url: string | null;
	cover_srcset: string | null;
	pubdate: string | null;
	/** Page count from calibre 9+ (Count pages); null when not counted. */
	pages?: number | null;
	/** How far the user is into the book (0-100), from Kobo, KOSync or the web reader; null when unknown. */
	progress?: number | null;
	date_added: string | null;
	last_modified: string | null;
	/** Sanitized server-side; safe to render with {@html}. */
	description_html: string | null;
	tags: NamedRef[];
	languages: NamedRef<string>[];
	publishers: NamedRef[];
	identifiers: Identifier[];
	custom_columns: CustomColumn[];
	/** For people who may edit: every custom column, with this book's value or none. */
	editable_columns?: EditableColumn[];
	formats: BookFormat[];
	read: boolean;
	read_status: ReadStatus;
	archived: boolean;
	/** Shelves visible to the viewer (own + public) that hold this book; [] for guests. */
	shelf_ids: number[];
}

export type BookSort =
	| 'new'
	| 'old'
	| 'lastread'
	| 'abc'
	| 'zyx'
	| 'pubnew'
	| 'pubold'
	| 'authaz'
	| 'authza'
	| 'seriesasc'
	| 'seriesdesc'
	| 'ratingdesc'
	| 'ratingasc'
	| `cc${number}desc`
	| `cc${number}asc`
	| 'pagesasc'
	| 'pagesdesc';

export type BrowseKind =
	| 'authors'
	| 'series'
	| 'tags'
	| 'publishers'
	| 'languages'
	| 'ratings'
	| 'formats';

/** One entry of a browse list. Ids are numbers except formats (the format code) and "-1" for "None". */
export interface BrowseEntry {
	id: number | string;
	name: string;
	/** Authors only: "Austen, Jane", which the list is ordered by. */
	sort?: string;
	count: number;
	/** Series only: the book whose cover stands for the series (the user's "Series cover" choice). */
	cover?: { book_id: number; title: string; cover_url: string | null; cover_srcset: string | null } | null;
}

export interface BrowseBooks extends SortedPaged<BookListItem> {
	id: string;
	name: string;
}

export interface Shelf {
	id: number;
	name: string;
	is_public: boolean;
	is_owner: boolean;
	kobo_sync: boolean;
	count: number;
}

export interface ShelfWithBooks extends Shelf {
	sort: string;
	books: Paged<BookListItem>;
}

export interface MagicShelf {
	id: number;
	name: string;
	icon: string | null;
	is_public: boolean;
	is_system: boolean;
	is_owner: boolean;
	/** Synced to the owner's Kobo as a collection (needs Kobo sync and magic shelf sync on). */
	kobo_sync: boolean;
	count: number | null;
}

export interface MagicShelfWithBooks extends MagicShelf {
	sort: string;
	books: Paged<BookListItem>;
}

export type QuickKind = 'books' | 'authors' | 'series' | 'tags' | 'publishers';

export interface QuickBook {
	id: number;
	title: string;
	authors: string[];
	series: string | null;
	series_index: number | null;
	cover_url: string | null;
}

export interface QuickEntity {
	id: number;
	name: string;
	count: number;
}

/** GET /search/quick: kinds hidden from the user's sidebar are absent. */
export type QuickSearch = { q: string; books?: { items: QuickBook[]; total: number } } & {
	[K in Exclude<QuickKind, 'books'>]?: { items: QuickEntity[]; total: number };
};

export type SuggestKind = 'authors' | 'tags' | 'series' | 'publishers' | 'languages';

export interface Suggestion {
	id?: number | string;
	name: string;
}

export interface Suggestions {
	kind: SuggestKind;
	items: Suggestion[];
}

/** One row of GET /tasks (cps/tasks_status.render_task_status). */
export interface TaskItem {
	task_id: string;
	/** Localised status label ("Waiting", "Started", ...). */
	status: string;
	/** 0 waiting, 1 failed, 2 started, 3 finished, 4 ended, 5 cancelled. */
	stat: number;
	/** "Convert: book.epub -> mobi" style label, name plus message. */
	taskMessage: string;
	/** "42 %" */
	progress: string;
	user: string;
	/** eReader emails: the address this task sends to (one task per address). */
	recipient?: string;
	is_cancellable: boolean;
	error: string | null;
	/** "yyyy-MM-dd HH:mm", only once the task has started. */
	starttime?: string;
	runtime?: string;
}

/** One sendable format from GET /ereaders?book_id= (helper.check_send_to_ereader). */
export interface EreaderFormat {
	format: string;
	/** 0 send as is, 1 convert from EPUB, 2 convert from AZW3. */
	convert: number;
	/** Label like "Send epub to eReader". */
	text: string;
}

/** GET /ereaders (cps/api/actions.py list_ereaders). */
export interface EreaderOptions {
	/** Bare addresses, as sent to the server. */
	emails: string[];
	/** The same addresses with the label the user gave each ("My Paperwhite"), "" when none. */
	ereaders?: { address: string; label: string }[];
	subject: string;
	allow_additional_emails: boolean;
	mail_configured: boolean;
	can_send: boolean;
	book_id?: number;
	formats?: EreaderFormat[];
}

/** 202 from POST /books/:id/send. */
export interface SendResult {
	queued: true;
	book_id: number;
	format: string;
	convert: number;
	recipients: string[];
	tasks: TaskItem[];
}

/** 202 from POST /books/:id/convert. */
export interface ConvertResult {
	queued: true;
	book_id: number;
	from: string;
	to: string;
	task_id: string | null;
	tasks: TaskItem[];
}

/** 202 from POST /books/:id/epub-fixer (cps/api/cwa.py book_epub_fixer). */
export interface EpubFixerResult {
	started: true;
	book_id: number;
	format: string;
	message: string;
}

/** POST /shelves/:id/books: the shelf plus a per-book outcome. */
export interface ShelfAddResult extends Shelf {
	results: { book_id: number; status: 'added' | 'already_present' | 'not_found' }[];
}

// Shelf and magic shelf writes (cps/api/shelves.py).

export interface ShelfInput {
	name?: string;
	is_public?: boolean;
	kobo_sync?: boolean;
}

export interface ShelfAddResult extends Shelf {
	results: { book_id: number; status: 'added' | 'already_present' | 'not_found' }[];
}

/** One magic shelf rule, in jQuery QueryBuilder's shape; the backend reads `id`, `operator` and `value`. */
export interface MagicShelfRule {
	id: string;
	field: string;
	type: string;
	input?: string;
	operator: string;
	/** A list for 'in' and 'not_in'. */
	value: string | number | string[] | null;
}

/** A group of rules (cps/magic_shelf.build_query_from_rules); groups nest. */
export interface MagicShelfRuleGroup {
	condition: 'AND' | 'OR';
	rules: (MagicShelfRule | MagicShelfRuleGroup)[];
}

export interface MagicShelfInput {
	name?: string;
	icon?: string | null;
	is_public?: boolean;
	kobo_sync?: boolean;
	rules?: MagicShelfRuleGroup;
}

/** POST /magic-shelves/preview: what unsaved rules match; books newest first, at most 12. */
/** What a rule field holds in the library (GET /magic-shelves/values). */
export interface RuleValues {
	field: string;
	/** How many values match; items has the first 50. */
	total: number;
	items: { value: string; label: string; count: number }[];
}

export interface MagicShelfPreview {
	count: number;
	books: BookListItem[];
}

// Merged into MagicShelf above: the stored rules, sent only to the owner or an admin.
export interface MagicShelf {
	rules?: MagicShelfRuleGroup | null;
}

/** Self-service profile fields (cps/api/profile.serialize_profile). */
export interface ProfileSettings {
	email: string;
	kindle_mail: string;
	kindle_mail_subject: string;
	locale: string;
	default_language: string;
	auto_send_enabled: boolean;
	allow_additional_ereader_emails: boolean;
	/** The user's sidebar bits, including recent, duplicates and detail_random. */
	sidebar: Record<string, boolean>;
	can_rename: boolean;
	can_change_password: boolean;
}

/** GET /auth/me/profile and PATCH /auth/me: the /auth/me user plus its editable profile. */
export interface UserProfile extends User {
	profile: ProfileSettings;
	/** Only on GET /auth/me/profile: the choices for locale and default_language. */
	options?: { locales: string[]; languages: { code: string; name: string }[] };
}

/** PATCH /auth/me body; send only what changes. A password change needs both password fields. */
export interface ProfileChanges {
	name?: string;
	email?: string;
	kindle_mail?: string;
	kindle_mail_subject?: string;
	locale?: string;
	default_language?: string;
	auto_send_enabled?: boolean;
	allow_additional_ereader_emails?: boolean;
	sidebar?: Record<string, boolean>;
	current_password?: string;
	new_password?: string;
}

// --- Profile extras: Kobo sync, Hardcover token, linked OAuth accounts (cps/api/profile.py) ---

/** A registered OAuth provider and whether the current user is linked to it. */
export interface OAuthProviderLink {
	/** Provider id as a string; DELETE /auth/me/oauth/{id} unlinks. */
	id: string;
	/** "github", "google" or "generic". */
	name: string;
	/** "Google", "GitHub" or the admin's OpenID Connect button name. */
	label?: string;
	linked: boolean;
	/** The classic OAuth flow URL to navigate to for linking (null when not routable). */
	link_url: string | null;
}

// Declaration merging: these fields come with GET /auth/me/profile and PATCH /auth/me.
export interface ProfileSettings {
	/** Kobo sync is available and switched on server-side. */
	kobo_sync_enabled: boolean;
	kobo_token_exists: boolean;
	kobo_only_shelves_sync: boolean;
	/** Also receive other people's public shelves marked for Kobo sync. */
	kobo_sync_public_shelves: boolean;
	hardcover_supported: boolean;
	/** The token itself is never sent back. */
	hardcover_token_set: boolean;
	/** Login type is OAuth; oauth_providers is empty otherwise. */
	oauth_enabled: boolean;
	oauth_providers: OAuthProviderLink[];
}

export interface ProfileChanges {
	/** Turning it on archives books on unsynced shelves, as the classic page does. */
	kobo_only_shelves_sync?: boolean;
	kobo_sync_public_shelves?: boolean;
	/** "" clears the token; a leading "Bearer " is stripped. Leave out to keep it. */
	hardcover_token?: string;
}

/** GET / DELETE /auth/me/kobo-token. */
export interface KoboTokenStatus {
	enabled: boolean;
	exists: boolean;
	/** Only on DELETE. */
	deleted?: number;
}

/** POST /auth/me/kobo-token: creates the token if missing. Secret; shown only to its owner. */
export interface KoboTokenInfo extends KoboTokenStatus {
	created: boolean;
	token: string;
	/** The api_endpoint value for Kobo eReader.conf; null if the Kobo routes aren't mounted. */
	api_endpoint: string | null;
	/** Set when the page was opened via localhost, where the URL won't work for a device. */
	warning: string | null;
}

// --- Registration, password reset, remote login (cps/api/auth.py) ---

/** AuthConfig fields added with registration support (cps/api/auth.py auth_config). */
export interface AuthConfigRegistration {
	registration_email_as_username?: boolean;
}

export interface RegisterRequest {
	/** Ignored when the server uses the email address as the username. */
	name?: string;
	email: string;
}

export interface AuthMessage {
	status: string;
	message: string;
}

export interface RemoteLoginStart {
	token: string;
	/** Path inside the app (prefix with `base`) where a logged-in user approves the token. */
	verify_path: string;
	/** The same page as a full URL, for typing or scanning on another device. */
	verify_url: string;
	expires_at: string;
}

export type RemoteLoginStatus =
	| { status: 'pending' }
	| { status: 'expired' }
	| { status: 'verified'; user: User };

/** GET /browse/authors/<id>/info — Goodreads author info, as the classic author page shows it. */
export interface AuthorInfo {
	enabled: boolean;
	name: string;
	/** Sanitised server-side (clean_html). */
	about_html: string | null;
	image_url: string | null;
	link: string | null;
	other_books: { title: string | null; url: string | null; image_url: string | null }[];
}

/** GET /shelves/<id>/downloads — every book on a shelf with its files (download role). */
export interface ShelfDownloads {
	id: number;
	name: string;
	items: {
		id: number;
		title: string;
		authors: string[];
		formats: { format: string; size: number | null; download_url: string }[];
	}[];
}

/** GET /avatars/me — the profile picture from user_profiles.json (a data: URI). */
export interface MyAvatar {
	name: string | null;
	image: string | null;
	/** Only admins assign pictures, as in the classic page. */
	can_edit: boolean;
}

// --- Display preferences (cps/api/profile.serialize_display) ---

/** One magic shelf this user can see or hide: their own, a system one, or another user's public one. */
export interface DisplayMagicShelf {
	id: number;
	name: string;
	icon: string | null;
	kind: 'own' | 'system' | 'public';
	/** For system shelves: the SYSTEM_SHELF_TEMPLATES key that hiding stores. */
	template_key: string | null;
	hidden: boolean;
}

export interface DisplayPreferences {
	magic_shelf_order_mode: string;
	magic_shelf_order_modes: string[];
	/** Every listed shelf id once, in the saved manual order. */
	magic_shelf_order: number[];
	magic_shelves: DisplayMagicShelf[];
	opds_root_order: string[];
	opds_hidden_entries: string[];
	opds_entries: { key: string; label: string }[];
	/** Which book's cover stands for a series on the Series page. */
	series_cover: string;
	series_cover_options: { key: string; label: string }[];
	home_page: string;
}

export interface ProfileSettings {
	display: DisplayPreferences;
}

export interface ProfileChanges {
	magic_shelf_order_mode?: string;
	magic_shelf_order?: number[];
	/** Full list of hidden system shelf template keys. */
	hidden_system_shelves?: string[];
	/** Full list of hidden public shelf ids (other users' shelves). */
	hidden_public_shelves?: number[];
	/** [] resets to the default order. */
	opds_root_order?: string[];
	opds_hidden_entries?: string[];
	/** [] resets to the default order. */
	sidebar_order?: SidebarSection[];
	sidebar_notices?: 'count' | 'dot' | 'off';
	series_cover?: string;
	home_page?: string;
	theme_palette?: 'night' | 'ink' | 'amethyst' | 'ember' | 'garnet' | 'oxblood' | 'walnut' | 'ebony';
	/** How an unsaved cover floats on the book edit page (lib/book/cover-fx.ts); "scry" is the default. */
	cover_preview_fx?: 'scry' | 'wane' | 'mist' | 'mist_wane' | 'echo' | 'off';
}
