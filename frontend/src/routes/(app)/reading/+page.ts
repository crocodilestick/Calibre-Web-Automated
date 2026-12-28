import { reading } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({ stats: await apiLoad(() => reading.stats({ fetch })) });
