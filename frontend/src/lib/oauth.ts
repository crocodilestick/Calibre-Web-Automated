/**
 * Whether signing in here can't work: the server marks its session cookie Secure and this
 * page came over plain HTTP, so the browser drops it. Browsers make an exception for localhost.
 */
export function needsHttps(httpsOnly: boolean | undefined, at: { protocol: string; hostname: string }): boolean {
	return !!httpsOnly && at.protocol === 'http:' && !['localhost', '127.0.0.1', '[::1]'].includes(at.hostname);
}

/** A provider's login_url with the web app page to come back to after the provider's sign-in. */
export function oauthHref(loginUrl: string, next: string): string {
	const sep = loginUrl.includes('?') ? '&' : '?';
	return `${loginUrl}${sep}next=${encodeURIComponent(next)}`;
}
