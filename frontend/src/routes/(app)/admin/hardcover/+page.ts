import { hardcover } from '$api';
import { admin, cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('admin:hardcover');
	const page = Number(url.searchParams.get('page')) || 1;
	const [list, applied, status, settings, config] = await Promise.all([
		apiLoad(() => hardcover.matches({ page }, { fetch })),
		apiLoad(() => hardcover.applied({ per_page: 10 }, { fetch })),
		apiLoad(() => hardcover.status({ fetch })),
		apiLoad(() => cwa.settings.get({ fetch })),
		apiLoad(() => admin.config.get({ fetch }))
	]);
	return { list, applied, status, settings, config };
};
