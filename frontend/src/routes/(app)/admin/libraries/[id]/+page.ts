import { libraries, originals } from '$api';
import { error } from '@sveltejs/kit';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const [state, kept] = await Promise.all([apiLoad(() => libraries.admin.get({ fetch })), apiLoad(() => originals.get({ fetch }))]);
	const library = state.items.find((l) => l.id === Number(params.id));
	if (!library) error(404, { message: 'This library is gone.' });
	return { library, people: state.people, originals: kept };
};
