import { adminServer, cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [config, settings] = await Promise.all([
		apiLoad(() => adminServer.viewConfig.get({ fetch })),
		apiLoad(() => cwa.settings.get({ fetch }))
	]);
	return { config, settings };
};
