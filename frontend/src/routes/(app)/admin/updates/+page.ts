import { cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

// The page asks GitHub about new releases itself: without internet that takes seconds.
export const load: PageLoad = async ({ fetch }) => ({ settings: await apiLoad(() => cwa.settings.get({ fetch })) });
