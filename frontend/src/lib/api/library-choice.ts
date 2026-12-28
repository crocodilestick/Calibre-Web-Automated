// The library chosen in the top bar. It belongs to this browser, so a phone and a desktop can
// show different ones; every GET carries it (client.ts) and the server narrows its lists to it.

const KEY = 'cwa-library';

/** A library's id, 'all' for every book, or null: nothing chosen, so the account's own library. */
export type LibraryChoiceValue = number | 'all' | null;

function read(): LibraryChoiceValue {
	try {
		const stored = localStorage.getItem(KEY);
		if (stored === 'all') return 'all';
		const id = Number(stored);
		return Number.isInteger(id) && id > 0 ? id : null;
	} catch {
		return null; // storage blocked
	}
}

// Kept in memory, so a tab stays on one library when another tab switches.
let choice = read();

export function chosenLibrary(): LibraryChoiceValue {
	return choice;
}

export function chooseLibrary(to: LibraryChoiceValue) {
	choice = to;
	try {
		if (to === null) localStorage.removeItem(KEY);
		else localStorage.setItem(KEY, String(to));
	} catch {
		// Storage blocked: the choice lasts until the page is closed.
	}
}

/** Drop a choice this account can't make (deleted, made private, another account). Returns the choice. */
export function forgetMissingLibrary(available: { id: number }[]): LibraryChoiceValue {
	if (typeof choice === 'number' && !available.some((l) => l.id === choice)) chooseLibrary(null);
	return choice;
}
