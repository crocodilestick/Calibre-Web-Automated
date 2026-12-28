import type { WikiPage } from './compile';

/** The pages by chapter, both in the wiki's own order. */
export function chapters(pages: WikiPage[]): { group: string; pages: WikiPage[] }[] {
	return [...new Set(pages.map((p) => p.group))].map((group) => ({ group, pages: pages.filter((p) => p.group === group) }));
}
