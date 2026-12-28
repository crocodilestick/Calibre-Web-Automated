import { redirect } from '@sveltejs/kit';
import { auth, type AuthConfig, type AuthNotice } from '$api';
import { nextPage } from '$lib/next-page';
import { oauthHref } from '$lib/oauth';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url }) => {
	const next = await nextPage(url);
	// Back from a provider that didn't accept the return, often because the phone opened it twice.
	const unfinished = url.searchParams.get('sign_in') === 'unfinished';
	const [config, first, notices] = await Promise.all([
		auth.config({ fetch }, true).catch((): AuthConfig | null => null),
		auth.me({ fetch }).catch(() => null),
		// A failed OAuth login comes back here with the reason queued on the server.
		auth.notices({ fetch }).catch((): AuthNotice[] => [])
	]);
	let me = first;
	if (unfinished && (!me || me.anonymous)) {
		// The other copy may still be signing in; give it a moment.
		await new Promise((done) => setTimeout(done, 1500));
		me = await auth.me({ fetch }).catch(() => null);
	}
	if (me && !me.anonymous) redirect(307, next);
	if (unfinished && !notices.length) {
		notices.push({ kind: 'error', message: 'The sign-in didn’t finish. Please try again.' });
	}
	if (config?.auto_login_url && !notices.length) {
		// CWA_OAUTH_AUTO_LOGIN_HOSTS: straight to the identity provider, as the classic home page does.
		window.location.replace(oauthHref(config.auto_login_url, next));
		return { config, next, notices, leaving: true };
	}
	return { config, next, notices, leaving: false };
};
