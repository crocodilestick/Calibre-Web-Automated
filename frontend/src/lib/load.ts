import { error, redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import { ApiError } from '$api';

/**
 * Runs an API call inside a load function and turns ApiErrors into SvelteKit
 * errors (401 goes back to the login page), so +error.svelte shows them.
 */
export async function apiLoad<T>(call: () => Promise<T>): Promise<T> {
	try {
		return await call();
	} catch (e) {
		if (e instanceof ApiError) {
			if (e.isUnauthorized) redirect(307, `${base}/login`);
			error(e.status, { message: e.message, code: e.code });
		}
		throw e;
	}
}
