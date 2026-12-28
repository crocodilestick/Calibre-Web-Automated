// The Refresh button asks the next load to bypass the server's magic shelf cache.
// A one-shot flag rather than ?refresh=1, so the URL (and links built from it by
// the pager and sort select) never carries the bypass along.

export const MAGIC_SHELF_DEP = 'app:magic-shelf';

let pending = false;

export function requestRefresh() {
	pending = true;
}

/** Whether a refresh was requested, clearing the request. */
export function takeRefresh(): boolean {
	const requested = pending;
	pending = false;
	return requested;
}
