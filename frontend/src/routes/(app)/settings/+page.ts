import { auth } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

// Every signed-in user edits their own profile through /auth/me; the Guest account
// used for anonymous browsing has none (the endpoint answers 403), so it is skipped.
export const load: PageLoad = async ({ fetch, parent }) => {
	const { user } = await parent();
	const profile = user.anonymous ? null : await apiLoad(() => auth.profile({ fetch }));
	return { profile };
};
