import { nextPage } from '$lib/next-page';
import { loadAuthPage } from '../login/config';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url }) => {
	const next = await nextPage(url);
	return { config: await loadAuthPage(fetch, next), next };
};
