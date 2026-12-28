import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { ApiError, auth, forgetMissingLibrary, shelves } from '$api';
import { reloadForLocale } from '$lib/i18n';
import { menuLibraries } from '$lib/state/session.svelte';
import type { LayoutLoad } from './$types';

export const load: LayoutLoad = async ({ fetch, url, untrack, depends }) => {
	depends('app:session');
	let user;
	try {
		user = await auth.me({ fetch });
	} catch (e) {
		if (e instanceof ApiError && e.isUnauthorized) {
			// untrack: reading the URL must not rerun this load on every navigation.
			const next = untrack(() => url.pathname + url.search);
			redirect(307, `${base}/login?next=${encodeURIComponent(next)}`);
		}
		throw e;
	}
	if (!user.anonymous) reloadForLocale(user.locale);
	const libraryChoice = forgetMissingLibrary(menuLibraries(user));
	// The sidebar's shelves; a failure here shouldn't take the whole app down.
	const [own, magic] = await Promise.all([
		shelves.list({ fetch }).catch((e) => {
			// A new server: nothing works until it has a library.
			if (e instanceof ApiError && e.code === 'library_not_configured') redirect(307, `${base}/setup`);
			return { items: [] };
		}),
		shelves.magic.list({ fetch }).catch(() => ({ items: [] }))
	]);
	return { user, shelves: own.items, magicShelves: magic.items, libraryChoice };
};
