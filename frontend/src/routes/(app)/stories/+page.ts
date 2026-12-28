import { stories } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:stories');
	return { list: await apiLoad(() => stories.list({ fetch })) };
};
