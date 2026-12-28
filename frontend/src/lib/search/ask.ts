/** Opens the search bar with some text in it, from anywhere in the app (see TopBar.svelte). */
export const ASK_EVENT = 'cwa:ask-search';

export function askSearch(text: string): void {
	window.dispatchEvent(new CustomEvent(ASK_EVENT, { detail: text }));
}
