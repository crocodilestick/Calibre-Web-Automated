import { describe, expect, it } from 'vitest';
import { clean, extractSettings, pageTitle, routePath } from './extract';
import { buildIndex } from './index-plugin';

describe('routePath', () => {
	it('drops route groups and +page', () => {
		expect(routePath('src/routes/(app)/admin/cwa/+page.svelte')).toBe('/admin/cwa');
		expect(routePath('src/routes/(app)/+page.svelte')).toBe('/');
	});
	it('skips dynamic routes', () => {
		expect(routePath('src/routes/(app)/book/[id]/+page.svelte')).toBeNull();
	});
});

describe('pageTitle and clean', () => {
	it('reads the static title without its suffix', () => {
		expect(pageTitle('<svelte:head><title>CWA settings · Admin</title></svelte:head>')).toBe('CWA settings');
		expect(pageTitle('<svelte:head><title>{x}</title></svelte:head>')).toBeNull();
	});
	it('tidies whitespace, entities and trailing colons', () => {
		expect(clean('  Port&nbsp;number:\n ')).toBe('Port number');
	});
});

const PAGE = `<script lang="ts">
	const GROUPS = [{ key: 'a', title: 'Security', description: 'Sessions and passwords' }];
</script>
{#snippet toggle(key: string, label: string, hint = '')}
	<Toggle {label} {hint} />
{/snippet}
{#snippet formats(key: string, label: string, hint: string, on: (f: string) => boolean)}
	<fieldset><legend>{label}</legend></fieldset>
{/snippet}
{#snippet group(key: string, title: string, description: string)}
	<Section {title} {description}>x</Section>
{/snippet}
<Section title="Services" description="Background services">
	{@render toggle('auto_convert', 'Auto-convert', 'Convert every ingested book to the target format.')}
	{@render formats('ignored', 'Ignored formats', 'Files in these formats are left out.', (f) => list('x').includes(f))}
	<h3 class="eyebrow mt-6">Scanning</h3>
	<Toggle bind:checked={x} label="Automatic scans" hint="Never blocks the app." />
	<label class="text-sm">Books per page
		<input class="input" />
	</label>
	<p class="text-sm">Format priority</p>
	<p class="mb-2 text-xs text-subtle">Used by keep highest quality.</p>
	<label class="text-sm">New password<input /></label>
	<p class="text-xs text-danger">The passwords don't match.</p>
</Section>
{@render group('library', 'Library', 'Where the library lives')}`;

describe('extractSettings', () => {
	const found = extractSettings(PAGE, '/admin/cwa', 'CWA settings');
	const by = (label: string) => found.find((s) => s.label === label);

	it('reads sections from markup, snippets and script lists', () => {
		expect(by('Services')).toMatchObject({ section: '', description: 'Background services' });
		expect(by('Library')).toMatchObject({ section: '', description: 'Where the library lives' });
		expect(by('Security')).toMatchObject({ section: '', description: 'Sessions and passwords' });
	});
	it('reads setting snippets with their key and hint', () => {
		expect(by('Auto-convert')).toMatchObject({
			key: 'auto_convert',
			section: 'Services',
			description: 'Convert every ingested book to the target format.',
			path: '/admin/cwa',
			page: 'CWA settings'
		});
		expect(by('Ignored formats')?.description).toBe('Files in these formats are left out.');
	});
	it('reads Toggle, label and text-sm headings, under their subheading', () => {
		expect(by('Automatic scans')).toMatchObject({ section: 'Services · Scanning', description: 'Never blocks the app.' });
		expect(by('Books per page')).toBeDefined();
		expect(by('Format priority')?.description).toBe('Used by keep highest quality.');
	});
	it("doesn't take error messages for descriptions", () => {
		expect(by('New password')?.description).toBe('');
	});
	it('ignores snippet placeholders', () => {
		expect(found.some((s) => s.label.includes('{'))).toBe(false);
	});
});

describe('the real index', () => {
	const { pages, settings } = buildIndex(process.cwd());
	const labels = (path: string) => settings.filter((s) => s.path === path).map((s) => s.label);

	it('finds the CWA settings on the tabs they moved to', () => {
		expect(labels('/admin/import')).toEqual(
			expect.arrayContaining(['Ignored formats', 'Allow uploads', 'Formats people can upload'])
		);
		expect(labels('/admin/import/conversion')).toEqual(
			expect.arrayContaining(['Target format', 'Never convert', 'Keep the original as well', 'Kindle EPUB fixer', 'Extra Calibre options'])
		);
		expect(labels('/admin/import/backups')).toEqual(expect.arrayContaining(['Back up imports', 'Remove after']));
		expect(labels('/admin/metadata')).toEqual(expect.arrayContaining(['Fetch metadata for new books', 'Provider order and switches', 'Fields to fetch']));
		expect(labels('/admin/metadata/repair')).toEqual(expect.arrayContaining(['Books with the wrong metadata', 'Books with missing details']));
		expect(labels('/admin/duplicates/settings')).toEqual(expect.arrayContaining(['Format priority', 'Duplicate detection', 'Scheduled scans (cron)']));
		expect(labels('/admin/hardcover')).toContain('Minimum confidence');
		expect(labels('/admin/maintenance')).toContain('Scheduled cleanup');
		expect(labels('/admin/updates')).toContain('Check for new versions every day');
		expect(labels('/admin/view')).toContain('Translation help notices');
		expect(labels('/settings/koreader/devices')).toContain('KOReader sync');
		expect(settings.find((s) => s.label === 'Wait before sending a new book')).toMatchObject({ key: 'auto_send_delay_minutes', path: '/admin/mail' });
	});
	it('finds what used to be under Configuration on its new tabs', () => {
		expect(labels('/admin/sign-in')).toEqual(expect.arrayContaining(['Login type', 'Sign in from another device', 'Header name', 'Team domain']));
		expect(labels('/admin/sign-in/registration')).toEqual(expect.arrayContaining(['Let anyone register', 'Browse without signing in']));
		expect(labels('/admin/sign-in/security')).toEqual(expect.arrayContaining(['Check new passwords', 'Limit failed sign-ins', 'Session protection']));
		expect(labels('/admin/libraries/folders')).toEqual(expect.arrayContaining(['Calibre library', 'Originals folder', 'Use plain English letters', 'Google Drive']));
		expect(labels('/admin/kobo')).toEqual(expect.arrayContaining(['Kobo sync for this server', 'Port for download links', 'Page count']));
		expect(labels('/admin/hardcover')).toContain('Send reading progress');
		expect(labels('/admin/integrations')).toContain('Your own request page');
		expect(labels('/admin/integrations/plugins')).toContain('Calibre plugins');
		expect(labels('/admin/logs')).toContain('Detail');
		expect(labels('/admin/server')).toContain('Certificate');
		expect(labels('/admin/metadata')).toEqual(expect.arrayContaining(['Write metadata and covers into book files', 'Goodreads API key']));
	});
	it('covers the user settings page and other admin pages', () => {
		expect(labels('/settings')).toEqual(expect.arrayContaining(['E-reader e-mail (Send to Kindle)', 'Password']));
		expect(labels('/admin/mail')).toContain('SMTP hostname');
		expect(labels('/admin/view')).toContain('Books per OPDS page');
	});
	it('gives every setting a label and a page', () => {
		for (const s of settings) {
			expect(s.label.length).toBeGreaterThan(1);
			expect(s.path.startsWith('/')).toBe(true);
		}
	});
	it('titles the static pages', () => {
		expect(pages).toEqual(expect.arrayContaining([{ path: '/admin/import', title: 'Import' }, { path: '/upload', title: 'Upload' }]));
	});
});
