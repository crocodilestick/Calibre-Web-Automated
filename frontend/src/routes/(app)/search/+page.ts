import { search } from '$api';
import { loadFilters } from '$lib/filters';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import { BOOK_SORT_VALUES } from '$lib/sorts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, parent }) => {
	const q = (url.searchParams.get('q') ?? '').trim();
	const { filters, filter } = await loadFilters(url, parent);
	if (!q) return { q, filters, filter, list: null };
	return {
		q,
		filters,
		filter,
		list: await apiLoad(() =>
			search.simple(q, { page: pageFrom(url), sort: sortFrom(url, BOOK_SORT_VALUES), filter }, { fetch })
		)
	};
};
