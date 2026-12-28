import { describe, expect, it } from 'vitest';
import type { User } from '$api';
import { canOpen, pageEntries, settingEntries, settingHash } from './entries';
import { findTarget } from './reveal';

const role = { admin: false, upload: false, edit: false, download: true, delete_books: false, edit_shelfs: false, viewer: true, passwd: true };
const sidebar = new Proxy({}, { get: () => true }) as User['sidebar'];
const reader = { anonymous: false, role, sidebar };
const adminUser = { anonymous: false, role: { ...role, admin: true, upload: true, edit: true }, sidebar };
const guest = { anonymous: true, role, sidebar };

describe('canOpen', () => {
	it('keeps admin pages to admins', () => {
		expect(canOpen('/admin/cwa', reader)).toBe(false);
		expect(canOpen('/admin/cwa', adminUser)).toBe(true);
		expect(canOpen('/upload', reader)).toBe(false);
	});
	it('keeps account pages from guests', () => {
		expect(canOpen('/settings', guest)).toBe(false);
		expect(canOpen('/settings', reader)).toBe(true);
		expect(canOpen('/', null)).toBe(false);
	});
	it('offers download search only to people who may request books', () => {
		const kobo = { kobo_sync: false, kobo_magic_shelves: false };
		const off = { ...adminUser, features: { ...kobo, download_sources: false } };
		expect(canOpen('/admin/integrations', off)).toBe(true);
		expect(canOpen('/search/sources', off)).toBe(false);
		const on = { ...adminUser, features: { ...kobo, download_sources: true } };
		expect(canOpen('/search/sources', on)).toBe(true);
		expect(canOpen('/admin/integrations', { ...reader, features: on.features })).toBe(false);
	});
});

describe('settingEntries', () => {
	const indexed = [
		{ label: 'Ignored formats', description: '', section: 'Ingest', path: '/admin/cwa', page: 'CWA settings' },
		{ label: 'E-mail', description: '', section: 'Profile', path: '/settings', page: 'Profile' }
	];
	it('hides admin settings from readers', () => {
		expect(settingEntries(indexed, reader).map((s) => s.label)).toEqual(['E-mail']);
		expect(settingEntries(indexed, adminUser).map((s) => s.label)).toEqual(['Ignored formats', 'E-mail']);
		expect(settingEntries(indexed, guest)).toEqual([]);
	});
	it('links straight to the setting', () => {
		expect(settingEntries(indexed, adminUser)[0].hash).toBe('#find=Ignored%20formats');
		expect(findTarget(settingHash('Authors shown before “more”'))).toBe('Authors shown before “more”');
		expect(findTarget('#top')).toBeNull();
	});
});

describe('pageEntries', () => {
	it('names the account page by role and hides admin pages', () => {
		const indexed = [{ path: '/admin/cwa', title: 'CWA settings' }, { path: '/upload', title: 'Upload' }];
		const forReader = pageEntries(indexed, reader).map((p) => p.title);
		expect(forReader).toContain('Your settings');
		expect(forReader).not.toContain('CWA settings');
		expect(forReader).not.toContain('Upload');
		const forAdmin = pageEntries(indexed, adminUser).map((p) => p.title);
		expect(forAdmin).toEqual(expect.arrayContaining(['Profile', 'CWA settings', 'Upload', 'Settings', 'Authors']));
	});
	it('leaves out lists hidden from the sidebar', () => {
		const noAuthors = { ...reader, sidebar: { ...sidebar, author: false } as User['sidebar'] };
		expect(pageEntries([], noAuthors).map((p) => p.title)).not.toContain('Authors');
	});
});
