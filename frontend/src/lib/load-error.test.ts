import { describe, expect, it } from 'vitest';
import { ApiError, NetworkError } from '$api';
import { isUnreachable } from './load-error';

describe('isUnreachable', () => {
	it('is true when a request or a page\'s code never arrived', () => {
		expect(isUnreachable(new NetworkError(null))).toBe(true);
		for (const said of [
			'Failed to fetch dynamically imported module: http://x/_app/immutable/nodes/1.js',
			'error loading dynamically imported module: http://x/1.js',
			'Importing a module script failed.'
		]) {
			expect(isUnreachable(new TypeError(said))).toBe(true);
		}
	});

	it('is false for faults in the page and errors the server answered with', () => {
		expect(isUnreachable(new TypeError("Cannot read properties of undefined (reading 'id')"))).toBe(false);
		expect(isUnreachable(new ApiError(500, 'internal_server_error', 'An unexpected error occurred'))).toBe(false);
	});
});
