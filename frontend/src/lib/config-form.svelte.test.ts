import { afterEach, describe, expect, it, vi } from 'vitest';
import { admin, type BasicConfig } from '$lib/api/admin';
import { ConfigForm } from './config-form.svelte';

const config = (over: Record<string, unknown> = {}) =>
	({
		features: { uploading: true, upload_formats: 'epub,pdf', external_port: null, kobo_pages_column: 0, goodreads_api_key_set: true, request_url: null, ...over },
		security: { password_min_length: 8, session_protection: 1, check_extensions: true },
		choices: { features: { kobo_pages_column: [{ value: 0, label: 'None' }, { value: 3, label: 'Pages' }] } }
	}) as unknown as BasicConfig;

afterEach(() => vi.restoreAllMocks());

describe('ConfigForm', () => {
	it('counts a value as changed only while it differs from the saved one', () => {
		const f = new ConfigForm(config());
		f.set('features.uploading', false);
		expect(f.changes(['features.uploading'])).toEqual({ 'features.uploading': false });
		f.set('features.uploading', true);
		expect(f.changes(['features.uploading'])).toEqual({});
		f.set('features.request_url', '');
		expect(f.changes(['features.request_url'])).toEqual({});
	});

	it('turns dropdown and number text back into numbers, and an emptied port into none', () => {
		const f = new ConfigForm(config({ external_port: 8083 }));
		f.set('features.kobo_pages_column', '3');
		f.set('features.external_port', '');
		expect(f.changes(['features.kobo_pages_column', 'features.external_port'])).toEqual({ 'features.kobo_pages_column': 3, 'features.external_port': null });
		expect(f.blocked(['features.external_port'])).toBe(false);
		expect(f.choices('features.kobo_pages_column')).toEqual([{ value: '0', label: 'None' }, { value: '3', label: 'Pages' }]);
	});

	it('blocks saving a password length the server would refuse', () => {
		const f = new ConfigForm(config());
		for (const bad of ['', '0', '41', '2.5']) {
			f.set('security.password_min_length', bad);
			expect(f.blocked(['security.password_min_length'])).toBe(true);
		}
		f.set('security.password_min_length', '12');
		expect(f.blocked(['security.password_min_length'])).toBe(false);
	});

	it('knows a secret is stored without ever showing it', () => {
		const f = new ConfigForm(config());
		expect(f.hasSecret('features.goodreads_api_key')).toBe(true);
		expect(f.str('features.goodreads_api_key')).toBe('');
		f.set('features.goodreads_api_key', 'abc');
		f.set('features.goodreads_api_key', '');
		expect(f.changes(['features.goodreads_api_key'])).toEqual({});
	});

	it('saves its own keys, grouped, and keeps edits made elsewhere on the tab', async () => {
		const update = vi.spyOn(admin.config, 'update').mockResolvedValue({ config: config({ uploading: false }), restart_required: true, warnings: ['Careful'] });
		const f = new ConfigForm(config());
		f.set('features.uploading', false);
		f.set('security.check_extensions', false);
		f.set('features.upload_formats', 'epub');
		await f.save('Uploads', ['features.uploading', 'security.check_extensions']);
		expect(update).toHaveBeenCalledWith({ features: { uploading: false }, security: { check_extensions: false } });
		expect(f.bool('features.uploading')).toBe(false);
		expect(f.changes(['features.uploading', 'security.check_extensions'])).toEqual({});
		expect(f.changes(['features.upload_formats'])).toEqual({ 'features.upload_formats': 'epub' });
		expect(f.restarting).toBe(true);
		expect(f.warnings).toEqual(['Careful']);
	});

	it('keeps the edits when the server refuses them', async () => {
		vi.spyOn(admin.config, 'update').mockRejectedValue(new Error('No such file'));
		const f = new ConfigForm(config());
		f.set('features.uploading', false);
		expect(await f.save('Uploads', ['features.uploading'])).toBeUndefined();
		expect(f.task('Uploads').error).toBe('No such file');
		expect(f.changes(['features.uploading'])).toEqual({ 'features.uploading': false });
	});
});
