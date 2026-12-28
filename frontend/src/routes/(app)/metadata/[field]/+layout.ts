import { error } from '@sveltejs/kit';
import { MANAGED_FIELDS, metadataManager, type ManagedField } from '$api';
import { apiLoad } from '$lib/load';
import type { LayoutLoad } from './$types';

export const load: LayoutLoad = async ({ fetch, params, depends }) => {
	depends('app:metadata');
	const field = params.field as ManagedField;
	if (!MANAGED_FIELDS.includes(field)) error(404, { message: 'Unknown field', code: 'not_found' });
	return { field, list: await apiLoad(() => metadataManager.list(field, { fetch })) };
};
