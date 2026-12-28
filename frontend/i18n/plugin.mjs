// @ts-nocheck
/** The build side of the translations: wraps texts in .svelte and .ts files (transform.mjs).
 * A Vite plugin rather than a Svelte preprocessor, so svelte-check reads the source as written. */
import { SKIP_FILES, transformScript, transformSvelte } from './transform.mjs';

/** @returns {import('vite').Plugin} */
export function i18n() {
	return {
		name: 'cwa-i18n',
		enforce: 'pre',
		transform(code, id) {
			if (!/\.(svelte|ts)$/.test(id) || !id.includes('/src/') || id.includes('/node_modules/') || SKIP_FILES.test(id)) return;
			const out = (id.endsWith('.svelte') ? transformSvelte : transformScript)(code, id);
			return out.map ? { code: out.code, map: out.map } : undefined;
		}
	};
}
