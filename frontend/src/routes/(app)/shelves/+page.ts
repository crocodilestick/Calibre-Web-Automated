import { shelves } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [own, magic] = await Promise.all([
		apiLoad(() => shelves.list({ fetch })),
		apiLoad(() => shelves.magic.list({ fetch }))
	]);
	return { shelves: own.items, magicShelves: magic.items };
};
