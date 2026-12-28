import { admin } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({ config: await apiLoad(() => admin.config.get({ fetch })) });
