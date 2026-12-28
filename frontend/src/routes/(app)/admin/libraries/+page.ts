import { libraries } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	// Reloaded with the menu after a change: an older answer would put the page back as it was.
	depends('app:session');
	return { state: await apiLoad(() => libraries.admin.get({ fetch })) };
};
