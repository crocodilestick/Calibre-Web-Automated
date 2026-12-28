import { books, recap } from '$api';
import { loadFilters } from '$lib/filters';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import { BOOK_SORT_VALUES } from '$lib/sorts';
import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { takeOpening } from '$lib/home';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, parent }) => {
	if (takeOpening() && !url.search) {
		const home = (await parent()).user.home_page;
		if (home && home !== 'books') redirect(307, `${base}/${home}`);
	}
	const { filters, filter } = await loadFilters(url, parent);
	return {
		filters,
		filter,
		list: await apiLoad(() =>
			books.list({ page: pageFrom(url), sort: sortFrom(url, BOOK_SORT_VALUES), filter }, { fetch })
		),
		// The year-in-books banner streams in; a failure just leaves it out.
		teaser: recap.teaser({ fetch }).catch(() => null)
	};
};
