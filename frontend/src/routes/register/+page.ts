import { loadAuthPage } from '../login/config';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({ config: await loadAuthPage(fetch) });
