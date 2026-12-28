import { error } from '@sveltejs/kit';
import { shelves } from '$api';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import { SHELF_SORT_VALUES, idFrom } from '../shelf-sorts';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, url }) => {
	const id = idFrom(params.id);
	if (id === null) error(404, { message: 'Shelf not found' });
	return {
		shelf: await apiLoad(() =>
			shelves.get(id, { page: pageFrom(url), sort: sortFrom(url, SHELF_SORT_VALUES) }, { fetch })
		)
	};
};
