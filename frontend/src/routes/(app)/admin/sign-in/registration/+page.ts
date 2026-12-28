import { admin } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('admin:domains');
	const [config, domains] = await apiLoad(() => Promise.all([admin.config.get({ fetch }), admin.domains.list({ fetch })]));
	return { config, domains };
};
