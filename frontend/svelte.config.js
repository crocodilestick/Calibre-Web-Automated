import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
	preprocess: vitePreprocess(),
	kit: {
		// A single-page app: Flask answers the address of every page (PAGES in cps/spa.py)
		// with index.html, so client-side routing takes over.
		adapter: adapter({ fallback: 'index.html', strict: false }),
		alias: { $api: 'src/lib/api' }
	}
};

export default config;
