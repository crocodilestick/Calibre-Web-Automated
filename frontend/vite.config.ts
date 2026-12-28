import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vitest/config';
import { i18n } from './i18n/plugin.mjs';
import { searchIndex } from './src/lib/search/index-plugin';
import { wiki } from './src/lib/wiki/plugin';

// `npm run dev` proxies everything the app fetches from the Flask server, so the
// session cookie and CSRF token are first-party, exactly as in production. /kobo is
// here because the Kobo api_endpoint URL is built from the host the page was opened on.
// The app has pages of its own at /login and /read/<id>, so those are matched closely.
const backend = process.env.CWA_BACKEND ?? 'http://localhost:8083';
const proxied = ['/api', '/cover', '/download', '^/read/\\d+/.', '/show', '/static', '/kosync', '/grimmory', '/opds', '/kobo', '^/login/.', '/logout', '/link', '/unlink', '/i18n.js'];

export default defineConfig({
	plugins: [tailwindcss(), searchIndex(), wiki(), i18n(), sveltekit()],
	server: {
		// CWA_DEV_POLL=1 (set by dev/ui-demo/docker-compose.yml) polls for changes where
		// file events don't reach the container.
		watch: process.env.CWA_DEV_POLL ? { usePolling: true, interval: 300 } : undefined,
		proxy: Object.fromEntries(proxied.map((path) => [path, { target: backend, changeOrigin: false }]))
	},
	test: {
		include: ['src/**/*.test.ts'],
		environment: 'node'
	}
});
