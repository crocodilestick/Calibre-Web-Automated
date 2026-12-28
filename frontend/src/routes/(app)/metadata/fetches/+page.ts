import { metadataRefresh, REFRESH_GROUPS, type RefreshGroup } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

/** The run in ?run=, or else the latest. */
export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('app:metadata-fetches');
	const overview = await apiLoad(() => metadataRefresh.overview({ fetch }));
	const id = Number(url.searchParams.get('run')) || overview.runs[0]?.id;
	const wanted = url.searchParams.get('show') as RefreshGroup;
	const show: RefreshGroup | 'all' = REFRESH_GROUPS.includes(wanted) ? wanted : 'all';
	const page = Number(url.searchParams.get('page')) || 1;
	return { overview, show, detail: id ? await apiLoad(() => metadataRefresh.get(id, show, page, { fetch })) : null };
};
