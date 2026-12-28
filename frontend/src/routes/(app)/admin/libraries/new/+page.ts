import { libraries, originals } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [state, kept] = await Promise.all([apiLoad(() => libraries.admin.get({ fetch })), apiLoad(() => originals.get({ fetch }))]);
	return { people: state.people, originals: kept };
};
