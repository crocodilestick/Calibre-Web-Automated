import { error } from '@sveltejs/kit';
import { books } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const id = Number(params.id);
	if (!Number.isInteger(id) || id < 1) error(404, { message: 'Book not found' });
	return { book: await apiLoad(() => books.get(id, { fetch })) };
};
