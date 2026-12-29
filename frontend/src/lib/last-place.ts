// The page a book was opened from, so removing the book leads back there: the publisher,
// the shelf or the search, with its page, sort and filters.
import { goto, invalidateAll } from '$app/navigation';
import { base } from '$app/paths';
import { page } from '$app/state';
import { ApiError, browse, type BrowseKind } from '$api';

const KEY = 'cwa.lastPlace';

/** Call after every navigation. A book's own pages don't count: they go with the book. */
export function rememberPlace(url: URL) {
	if (url.pathname.startsWith(`${base}/book/`)) return;
	try {
		// sessionStorage, so a reload of the book page keeps it and each tab has its own.
		sessionStorage.setItem(KEY, url.pathname + url.search);
	} catch {
		/* no storage: a removal leads to the stacks */
	}
}

function remembered(): string {
	try {
		const place = sessionStorage.getItem(KEY);
		if (place?.startsWith(`${base}/`)) return place;
	} catch {
		/* as above */
	}
	return `${base}/`;
}

/**
 * `place`, unless its last book has left it. A publisher, author, tag... then has no page any
 * more: the list of all of them, or the stacks when this account can't see that list.
 */
export async function placeOrList(place: string): Promise<string> {
	const [, kind, id] = place.slice(base.length).match(/^\/browse\/([^/?]+)\/([^/?]+)/) ?? [];
	if (!kind) return place;
	try {
		// Asked without the page's filters: one that hides every book left is still a place to be.
		const { total } = await browse.books(kind as BrowseKind, decodeURIComponent(id), { per_page: 1 });
		if (total) return place;
	} catch (e) {
		if (!(e instanceof ApiError && e.status === 404)) return place;
	}
	return browse.list(kind as BrowseKind).then(
		() => `${base}/browse/${kind}`,
		() => `${base}/`
	);
}

/** Leave the page of a book that is gone, by default for where the book was opened from. */
export async function leaveRemovedBook(place = remembered()) {
	const how = { replaceState: true, invalidateAll: true };
	await goto(await placeOrList(place), how);
	// That page can be gone too: a shelf deleted meanwhile, or another account's.
	if (page.error) await goto(`${base}/`, how);
}

/** Show the list on screen again after its books changed. */
export async function reloadList() {
	const here = page.url.pathname + page.url.search;
	const place = await placeOrList(here);
	if (place === here) await invalidateAll();
	else await goto(place, { replaceState: true, invalidateAll: true });
}
