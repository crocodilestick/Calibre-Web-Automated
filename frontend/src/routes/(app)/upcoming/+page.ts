import { seriesNews, upcoming } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends, url }) => {
	depends('app:upcoming');
	const [list, news] = await Promise.all([
		apiLoad(() => upcoming.list({ fetch })),
		// The page works without it.
		seriesNews.list({ fetch }).catch(() => null)
	]);
	return { list, news, q: (url.searchParams.get('q') ?? '').trim() };
};
