declare module 'virtual:search-index' {
	import type { IndexedPage, IndexedSetting } from '$lib/search/extract';
	export const pages: IndexedPage[];
	export const settings: IndexedSetting[];
}
