// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import sitemap from '@astrojs/sitemap';
import { sidebar } from './src/sidebar.mjs';
import { LOCALES, LANGUAGE_REDIRECT } from './src/locales.mjs';

// The public address; SITE_URL overrides it.
const SITE = process.env.SITE_URL ?? 'https://calibre-web-automated.org';

export default defineConfig({
	site: SITE,
	redirects: {
		'/docs': '/docs/start/what-is-cwa/',
		...Object.fromEntries(
			Object.keys(LOCALES)
				.filter((l) => l !== 'root')
				.flatMap((l) => [`/${l}`, `/${l}/docs`].map((from) => [from, `/${l}/docs/start/what-is-cwa/`])),
		),
		'/docs/settings/configuration': '/docs/settings/',
		'/docs/settings/domains': '/docs/settings/sign-in/#registration',
	},
	integrations: [
		// Starlight's own sitemap (same language links), minus the unlisted release pages.
		sitemap({
			filter: (page) => !page.includes('/releases/'),
			i18n: {
				defaultLocale: 'root',
				locales: Object.fromEntries(Object.entries(LOCALES).map(([key, { lang }]) => [key, lang])),
			},
		}),
		starlight({
			title: 'Calibre-Web Automated',
			description:
				'Docs for Calibre-Web Automated (CWA), the self-hosted home for your calibre library that does the chores for you.',
			// English stays at the root (/docs/...); other languages at /<locale>/docs/...
			// Pages missing in a language show the English page with a notice.
			defaultLocale: 'root',
			locales: LOCALES,
			logo: { src: './src/assets/mark.svg', alt: 'CWA' },
			favicon: '/favicon.svg',
			social: [
				{ icon: 'github', label: 'GitHub', href: 'https://github.com/crocodilestick/Calibre-Web-Automated' },
				{ icon: 'discord', label: 'Discord', href: 'https://discord.gg/EjgSeek94R' },
			],
			// The public repo, which holds these files once 5.0 is published.
			editLink: { baseUrl: 'https://github.com/crocodilestick/Calibre-Web-Automated/edit/main/website/' },
			lastUpdated: true,
			customCss: ['./src/styles/night-shelf.css'],
			components: {
				SiteTitle: './src/components/SiteTitle.astro',
				ThemeProvider: './src/components/ThemeProvider.astro',
				ThemeSelect: './src/components/ThemeSelect.astro',
				LanguageSelect: './src/components/LanguageSelect.astro',
				Banner: './src/components/Banner.astro',
			},
			head: [
				{ tag: 'meta', attrs: { name: 'theme-color', content: '#0e1a17' } },
				// Link previews (WhatsApp, Discord, Reddit...). Starlight adds title and description.
				{ tag: 'meta', attrs: { property: 'og:image', content: new URL('/og.jpg', SITE).href } },
				{ tag: 'meta', attrs: { property: 'og:image:width', content: '1200' } },
				{ tag: 'meta', attrs: { property: 'og:image:height', content: '630' } },
				// Sends a first-time visitor to their device's language; a choice in the picker wins.
				{ tag: 'script', content: LANGUAGE_REDIRECT },
			],
			sidebar,
		}),
	],
});
