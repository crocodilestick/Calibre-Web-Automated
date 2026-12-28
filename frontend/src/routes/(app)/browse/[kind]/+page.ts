import { browse } from '$api';
import { apiLoad } from '$lib/load';
import { kindFrom } from '../kinds';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const kind = kindFrom(params.kind);
	const list = await apiLoad(() => browse.list(kind, { fetch }));
	return { kind, items: list.items };
};
