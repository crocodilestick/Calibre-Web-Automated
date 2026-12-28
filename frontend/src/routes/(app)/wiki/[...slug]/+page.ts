import { error } from '@sveltejs/kit';
import { wiki } from '$lib/state/wiki.svelte';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ params }) => {
	const pages = await wiki.loadPages();
	const slug = params.slug.replace(/\/$/, '');
	const at = pages.findIndex((p) => p.slug === slug);
	if (at === -1) error(404, 'The wiki has no such page.');
	return { page: pages[at], before: pages[at - 1] ?? null, after: pages[at + 1] ?? null };
};
