import { cwa, type CwaSettings, type CwaSettingValue } from '$lib/api/admin';
import { cronError, numberErrors } from '$lib/cwa-settings';
import type { SettingsForm } from '$lib/settings-form';
import { Task } from '$lib/task.svelte';

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/**
 * The CWA automation settings (/api/v1/cwa/settings) as one page edits them. They are
 * spread over the settings tabs where people look for them (Import, Metadata, Duplicates,
 * KOReader, ...), and each section saves only its own fields.
 */
export class CwaForm implements SettingsForm<CwaSettings> {
	saved = $state<CwaSettings>() as CwaSettings;
	values = $state<Record<string, CwaSettingValue>>({});
	#tasks: Record<string, Task> = {};

	constructor(settings: CwaSettings) {
		this.saved = structuredClone(settings);
		this.values = structuredClone(settings.settings);
	}

	bool = (k: string) => this.values[k] === true;
	str = (k: string) => (this.values[k] == null ? '' : String(this.values[k]));
	list = (k: string) => (Array.isArray(this.values[k]) ? (this.values[k] as string[]) : []);
	set = (k: string, v: CwaSettingValue) => (this.values[k] = v);
	get tz() {
		return this.saved.server_timezone ?? '';
	}

	errors = $derived.by(() => {
		const out = numberErrors(this.values);
		const cron = cronError(this.str('duplicate_scan_cron'));
		if (cron) out.duplicate_scan_cron = cron;
		return out;
	});

	/** Unsaved values among these keys. */
	changes(keys: string[]): Record<string, CwaSettingValue> {
		return Object.fromEntries(
			keys.filter((k) => k in this.values && !same(this.values[k], this.saved.settings[k])).map((k) => [k, this.values[k]])
		);
	}
	blocked = (keys: string[]) => keys.some((k) => k in this.errors);

	/** Keys whose current value differs from the default. */
	nonDefault(keys: string[]): string[] {
		const d = this.saved.defaults;
		if (!d) return [];
		return keys.filter((k) => k in d && !same(this.values[k], d[k]));
	}
	restoreDefaults(keys: string[]) {
		const d = this.saved.defaults ?? {};
		for (const k of keys) if (k in d) this.values[k] = structuredClone($state.snapshot(d[k]) as CwaSettingValue);
	}
	discard(keys: string[]) {
		for (const k of keys) this.values[k] = structuredClone($state.snapshot(this.saved.settings[k]) as CwaSettingValue);
	}

	task(id: string): Task {
		return (this.#tasks[id] ??= new Task());
	}

	/** Save these keys; other sections' unsaved edits stay as they are. */
	async save(id: string, keys: string[]): Promise<CwaSettings | undefined> {
		const body = this.changes(keys);
		const result = await this.task(id).run(() => cwa.settings.update(body), 'Saved.');
		if (!result) return undefined;
		this.adopt(result, keys);
		return result;
	}

	/** Take settings the server now holds (after a save, or a change made elsewhere, such
	 *  as a newly installed provider); unsaved edits outside `keys` are kept. */
	adopt(result: CwaSettings, keys: string[] = []) {
		const pending = Object.fromEntries(
			Object.keys(this.values)
				.filter((k) => !keys.includes(k) && !same(this.values[k], this.saved.settings[k]))
				.map((k) => [k, $state.snapshot(this.values[k])])
		);
		this.saved = structuredClone(result);
		this.values = { ...structuredClone(result.settings), ...(pending as Record<string, CwaSettingValue>) };
	}
}
