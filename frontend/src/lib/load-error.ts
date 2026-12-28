import { NetworkError } from '$api';

/** What browsers say when a page's code did not arrive (Chrome, Firefox, Safari). */
const CODE_MISSING = /dynamically imported module|importing a module script failed/i;

/** Whether a page failed to load because the server did not answer, not because of a fault. */
export function isUnreachable(error: unknown): boolean {
	return error instanceof NetworkError || (error instanceof TypeError && CODE_MISSING.test(error.message));
}
