import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { auth, type AuthConfig } from '$api';

type Fetch = typeof fetch;

/** Login options plus "already logged in?" for the logged-out pages; a logged-in user goes home. */
export async function loadAuthPage(fetch: Fetch, next = `${base}/`): Promise<AuthConfig | null> {
	const [config, me] = await Promise.all([
		auth.config({ fetch }).catch((): AuthConfig | null => null),
		auth.me({ fetch }).catch(() => null)
	]);
	if (me && !me.anonymous) redirect(307, next);
	return config;
}
