import { cwa } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({ settings: await apiLoad(() => cwa.settings.get({ fetch })) });
