import { notifications } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({
	settings: await apiLoad(() => notifications.settings.get({ fetch }))
});
