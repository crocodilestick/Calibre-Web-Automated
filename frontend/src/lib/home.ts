// #381: each user picks the page the app opens on. Only the first page of a visit (or the
// page right after signing in) jumps there, so the Books link still shows the library.
import type { SidebarKey } from '$api';
import { BROWSE, LISTS } from '$lib/nav';

let opening = true;

/** True once: for the page that opens the app. */
export function takeOpening(): boolean {
	const first = opening;
	opening = false;
	return first;
}

/** Signing in counts as opening the app again. */
export function reopen() {
	opening = true;
}

export function markOpened() {
	opening = false;
}

/** `key` is the sidebar bit that must be on for the page to open. */
export const HOME_PAGES: { value: string; label: string; key?: SidebarKey }[] = [
	{ value: 'books', label: 'The stacks (all books)' },
	...BROWSE.map((b) => ({ value: `browse/${b.kind}`, label: b.label, key: b.key })),
	...LISTS.map((l) => ({ value: `lists/${l.kind}`, label: l.label, key: l.key })),
	{ value: 'shelves', label: 'Shelves' }
];
