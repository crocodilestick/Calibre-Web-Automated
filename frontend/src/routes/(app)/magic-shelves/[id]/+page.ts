import { error } from '@sveltejs/kit';
import { shelves } from '$api';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import { MAGIC_SHELF_SORT_VALUES, idFrom } from '../../shelves/shelf-sorts';
import { MAGIC_SHELF_DEP, takeRefresh } from './refresh';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, url, depends }) => {
	depends(MAGIC_SHELF_DEP);
	const id = idFrom(params.id);
	if (id === null) error(404, { message: 'Magic shelf not found' });
	const refresh = takeRefresh();
	return {
		shelf: await apiLoad(() =>
			shelves.magic.books(
				id,
				{ page: pageFrom(url), sort: sortFrom(url, MAGIC_SHELF_SORT_VALUES), refresh },
				{ fetch }
			)
		)
	};
};
