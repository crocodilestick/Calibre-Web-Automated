import { hardcover } from '$api';
import { apiLoad } from '$lib/load';
import { pageFrom } from '$lib/paging';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('admin:hardcover');
	const page = pageFrom(url);
	return { list: await apiLoad(() => hardcover.matches({ page }, { fetch })) };
};
