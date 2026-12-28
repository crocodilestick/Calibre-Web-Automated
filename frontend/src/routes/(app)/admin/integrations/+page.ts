import { sources } from '$api';
import { admin } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [settings, config] = await apiLoad(() => Promise.all([sources.settings.get({ fetch }), admin.config.get({ fetch })]));
	return { settings, config };
};
