import { loadAuthPage } from '../login/config';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url }) => ({
	config: await loadAuthPage(fetch),
	username: url.searchParams.get('username') ?? ''
});
