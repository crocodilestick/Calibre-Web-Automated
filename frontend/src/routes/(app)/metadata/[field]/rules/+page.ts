import { metadataManager, type ManagedField } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:metadata');
	return { rules: await apiLoad(() => metadataManager.rules.list(params.field as ManagedField, { fetch })) };
};
