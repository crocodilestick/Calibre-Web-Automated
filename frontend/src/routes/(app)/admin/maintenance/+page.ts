import { ApiError } from '$api';
import { cwa, cwaInfo } from '$lib/api/admin';
import { maintenance } from '$lib/api/maintenance';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

// The archive list is optional: the actions still work when it can't be read.
export const load: PageLoad = async ({ fetch }) => {
	const settings = await apiLoad(() => cwa.settings.get({ fetch }));
	const { current } = await apiLoad(() => maintenance.logs({ fetch }));
	try {
		const { items } = await cwaInfo.logs({ fetch });
		return { settings, current, logs: items, logsError: '' };
	} catch (e) {
		return { settings, current, logs: [], logsError: e instanceof ApiError ? e.message : 'Could not list the log archive' };
	}
};
