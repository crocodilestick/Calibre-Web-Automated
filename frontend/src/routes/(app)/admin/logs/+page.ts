import { admin, cwaInfo } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [logs, config] = await apiLoad(() => Promise.all([cwaInfo.logs({ fetch }), admin.config.get({ fetch })]));
	return { cwaLogs: logs.items, config };
};
