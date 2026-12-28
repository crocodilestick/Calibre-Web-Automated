import { goto, invalidateAll } from '$app/navigation';
import { chooseLibrary, type LibraryChoice, type LibraryChoiceValue } from '$api';
import { selection } from './selection.svelte';

/** Show one library, every book ('all') or your own (null), and reload what is on screen. */
export async function switchLibrary(to: LibraryChoiceValue) {
	chooseLibrary(to);
	// Picked books may not be in the new view, and bulk edits must not touch books out of sight.
	selection.clear();
	// Page 9 of all books may not exist in the library.
	const url = new URL(location.href);
	if (url.searchParams.has('page')) {
		url.searchParams.delete('page');
		await goto(url, { invalidateAll: true, replaceState: true, noScroll: true, keepFocus: true });
	} else {
		await invalidateAll(); // no navigation, so a page with unsaved edits keeps them
	}
}

export function libraryLabel(l: LibraryChoice) {
	return l.kind === 'own' ? 'My library' : l.name;
}
