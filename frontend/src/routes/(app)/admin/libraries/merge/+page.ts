import { libraryMerge } from '$lib/api/libraryMerge';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => apiLoad(() => libraryMerge.get({ fetch }));
