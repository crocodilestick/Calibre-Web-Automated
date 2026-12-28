import { duplicates } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('admin:duplicates');
	const page = Number(url.searchParams.get('page')) || 1;
	return { list: await apiLoad(() => duplicates.list({ page }, { fetch })) };
};
