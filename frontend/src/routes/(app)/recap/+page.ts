import { recap } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url }) => {
	const raw = Number(url.searchParams.get('year'));
	const year = Number.isInteger(raw) && raw > 1969 ? raw : null;
	return { recap: await apiLoad(() => recap.get(year, { fetch })) };
};
