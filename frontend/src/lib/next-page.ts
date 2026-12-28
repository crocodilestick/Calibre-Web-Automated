import { base, match } from '$app/paths';
import { safeNext } from './paging';

/** Where ?next= leads after signing in: a page of the app, else its start page. */
export async function nextPage(url: URL): Promise<string> {
	const to = safeNext(url.searchParams.get('next'), base);
	return (await match(new URL(to, url))) ? to : `${base}/`;
}
