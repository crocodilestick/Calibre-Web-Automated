/** Names for the server's keys, the same words as in the sidebar and the user form. */
import { humanize } from '$lib/task.svelte';

const SIDEBAR: Record<string, string> = {
	author: 'Authors',
	series: 'Series',
	category: 'Tags',
	publisher: 'Publishers',
	language: 'Languages',
	rating: 'Ratings',
	format: 'Formats',
	hot: 'Hot books',
	random: 'Discover',
	best_rated: 'Best rated',
	read_and_unread: 'Read / unread',
	archived: 'Hidden books',
	download: 'Downloaded',
	duplicates: 'Duplicates'
};

const ROLES: Record<string, string> = {
	admin: 'Administrator',
	download: 'Download books',
	upload: 'Upload books',
	edit: 'Edit metadata',
	delete_books: 'Delete books',
	edit_shelfs: 'Edit public shelves',
	passwd: 'Change own password',
	viewer: 'Read in browser'
};

/** Switches of the classic interface that no page of this one follows. */
const UNUSED = new Set(['recent', 'list', 'detail_random']);
/** The sidebar switches to show; Duplicates is a link only administrators have. */
export const sidebarKeys = (keys: string[], admin = true): string[] =>
	keys.filter((key) => !UNUSED.has(key) && (admin || key !== 'duplicates'));

const RUNS: Record<string, string> = {
	idle: 'Idle',
	scheduled: 'Scheduled',
	running: 'Running',
	finished: 'Finished',
	cancelled: 'Cancelled'
};

const JOBS: Record<string, string> = {
	auto_send: 'Automatic send',
	convert_library: 'Convert library',
	epub_fixer: 'EPUB fixer'
};

const TOTALS: Record<string, string> = {
	authors: 'Authors',
	books: 'Books',
	categories: 'Tags',
	series: 'Series',
	users: 'Users'
};

export const sidebarLabel = (key: string): string => SIDEBAR[key] ?? humanize(key);
export const roleLabel = (key: string): string => ROLES[key] ?? humanize(key);
/** The state of a background run, as the job lists show it. */
export const runLabel = (key: string): string => RUNS[key] ?? key;
export const jobLabel = (key: string): string => JOBS[key] ?? humanize(key);
/** The library totals on Settings > Server. */
export const totalLabel = (key: string): string => TOTALS[key] ?? humanize(key);
