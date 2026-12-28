declare module 'virtual:wiki' {
	import type { WikiPage } from '$lib/wiki/compile';
	/** The wiki in a language, or in English when it isn't translated into it. */
	export const load: (language: string) => Promise<{ pages: WikiPage[] }>;
}
declare module 'virtual:wiki-help' {
	import type { HelpEntry } from '$lib/wiki/help';
	export const load: (language: string) => Promise<{ help: HelpEntry[] }>;
}
