import { adminUserTable, type UserSortColumn } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import { pageFrom, sortFrom } from '$lib/paging';
import type { PageLoad } from './$types';

const SORTS = ['id', 'name', 'email', 'kindle_mail', 'locale', 'default_language', 'role', 'kobo_only_shelves_sync'] as const satisfies readonly UserSortColumn[];

export const load: PageLoad = async ({ fetch, url }) => {
	const q = url.searchParams.get('q') ?? '';
	const sort = sortFrom(url, SORTS) ?? 'id';
	const order = url.searchParams.get('order') === 'desc' ? 'desc' : 'asc';
	const [users, options, columns] = await Promise.all([
		apiLoad(() => adminUserTable.list({ q, page: pageFrom(url), sort, order }, { fetch })),
		adminUserTable.options({ fetch }).catch(() => null),
		adminUserTable.columns({ fetch }).then((r) => r.columns).catch(() => ({}) as Record<string, boolean>)
	]);
	return { q, sort, order, users, options, columns };
};
