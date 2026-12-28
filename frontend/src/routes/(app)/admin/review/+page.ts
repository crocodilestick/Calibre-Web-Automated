import { review } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('admin:review');
	const page = Number(url.searchParams.get('page')) || 1;
	const show = url.searchParams.get('show') ?? 'all';
	const state = url.searchParams.get('state') === 'reviewed' ? 'reviewed' : 'waiting';
	return { show, state, list: await apiLoad(() => review.list({ state, show, page }, { fetch })) };
};
