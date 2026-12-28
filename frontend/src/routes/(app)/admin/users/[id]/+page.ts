import { error } from '@sveltejs/kit';
import { admin } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const id = Number(params.id);
	if (!Number.isInteger(id) || id < 1) error(404, { message: 'User not found' });
	return { account: await apiLoad(() => admin.users.get(id, { fetch })) };
};
