import { browse, seriesNews } from '$api';
import { loadFilters } from '$lib/filters';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import { BOOK_SORT_VALUES } from '$lib/sorts';
import { kindFrom } from '../../kinds';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, url, parent, depends }) => {
	const kind = kindFrom(params.kind);
	const { filters, filter } = await loadFilters(url, parent);
	const { user } = await parent();
	depends('app:series-news');
	const [list, news] = await Promise.all([
		apiLoad(() =>
			browse.books(kind, params.id, { page: pageFrom(url), sort: sortFrom(url, BOOK_SORT_VALUES), filter }, { fetch })
		),
		// The page works without it.
		kind === 'series' && Number(params.id) > 0 && user.features?.upcoming
			? seriesNews.of(params.id, { fetch }).catch(() => null)
			: null
	]);
	return { kind, filters, filter, list, news };
};
