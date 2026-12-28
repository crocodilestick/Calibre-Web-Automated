import { metadataManager, type ManagedField } from '$api';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:metadata');
	return { changes: (await apiLoad(() => metadataManager.changes(params.field as ManagedField, { fetch }))).changes };
};
