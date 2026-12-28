import { metadataManager, type ManagedField } from '$api';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:metadata');
	const similar = await metadataManager.similar(params.field as ManagedField, { fetch }).catch(() => ({ groups: [] }));
	return { groups: similar.groups };
};
