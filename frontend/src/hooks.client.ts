import type { HandleClientError } from '@sveltejs/kit';
import { isUnreachable } from '$lib/load-error';

// Errors that are not ApiErrors: a lost connection, or a fault in the page. The code
// lets +error.svelte tell them apart.
export const handleError: HandleClientError = ({ error, status, message }) => {
	if (status !== 404) console.error(error);
	return isUnreachable(error) ? { message, code: 'unreachable' } : { message };
};
