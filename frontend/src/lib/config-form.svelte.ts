import { admin, type BasicConfig, type ConfigGroup, type ConfigSaveResult, type ConfigValue } from '$lib/api/admin';
import type { Choice } from '$lib/cwa-settings';
import type { SettingsForm } from '$lib/settings-form';
import { translateServer } from '$lib/i18n';
import { Task } from '$lib/task.svelte';

/** Number fields: lowest, highest, and whether they may be left empty. */
export const CONFIG_NUMBERS: Record<string, { min: number; max: number; optional?: boolean }> = {
	'features.external_port': { min: 1, max: 65535, optional: true },
	'security.password_min_length': { min: 1, max: 40 }
};

const split = (key: string): [string, string] => {
	const dot = key.indexOf('.');
	return [key.slice(0, dot), key.slice(dot + 1)];
};

/**
 * The server's configuration (/api/v1/admin/config) as one settings tab edits it. Keys are
 * "group.name", such as "features.uploading". The settings are spread over the tabs where
 * people look for them, and each section saves only its own.
 */
export class ConfigForm implements SettingsForm<ConfigSaveResult> {
	saved = $state<BasicConfig>() as BasicConfig;
	#edits = $state<Record<string, ConfigValue>>({});
	#tasks: Record<string, Task> = {};
	/** The last save made the server restart itself. */
	restarting = $state(false);
	warnings = $state<string[]>([]);

	constructor(config: BasicConfig) {
		this.saved = structuredClone(config);
	}

	#stored(key: string): ConfigValue {
		const [group, name] = split(key);
		return (this.saved[group] as ConfigGroup | undefined)?.[name] ?? null;
	}
	value = (key: string): ConfigValue => (key in this.#edits ? this.#edits[key] : this.#stored(key));
	bool = (key: string) => this.value(key) === true;
	str = (key: string) => String(this.value(key) ?? '');
	/** A secret never comes back from the server, only whether one is stored. */
	hasSecret = (key: string) => this.#stored(`${key}_set`) === true;

	set = (key: string, value: ConfigValue) => {
		if (typeof value === 'string' && (key in CONFIG_NUMBERS || typeof this.#stored(key) === 'number'))
			value = value.trim() === '' ? null : Number(value);
		const stored = this.#stored(key);
		// An empty box is the same as a setting that was never filled in.
		if (value === stored || (value === '' && stored === null)) delete this.#edits[key];
		else this.#edits[key] = value;
	};

	/** Delete a stored secret at the next save; an empty box alone means "keep it". */
	clearSecret = (key: string) => {
		this.#edits[key] = '';
	};
	clearsSecret = (key: string) => this.#edits[key] === '' && this.hasSecret(key);

	errors = $derived.by(() => {
		const out: Record<string, string> = {};
		for (const [key, { min, max, optional }] of Object.entries(CONFIG_NUMBERS)) {
			if (!(key in this.#edits)) continue;
			const v = this.#edits[key];
			if (v === null && optional) continue;
			if (typeof v !== 'number' || !Number.isInteger(v) || v < min || v > max) out[key] = `Must be a whole number between ${min} and ${max}`;
		}
		return out;
	});

	/** Custom columns this field can use, as options for a dropdown. */
	choices(key: string): Choice[] {
		const [group, name] = split(key);
		return (this.saved.choices?.[group]?.[name] ?? []).map((c) => ({ value: String(c.value), label: c.value === 0 ? translateServer(c.label) : c.label }));
	}

	changes(keys: string[]): Record<string, ConfigValue> {
		return Object.fromEntries(keys.filter((k) => k in this.#edits).map((k) => [k, this.#edits[k]]));
	}
	blocked = (keys: string[]) => keys.some((k) => k in this.errors);
	// The server doesn't say what its defaults are.
	nonDefault = () => [];
	restoreDefaults = () => {};
	discard(keys: string[]) {
		for (const k of keys) delete this.#edits[k];
	}

	task(id: string): Task {
		return (this.#tasks[id] ??= new Task());
	}

	/** Save these keys; other sections' unsaved edits stay as they are. */
	async save(id: string, keys: string[]): Promise<ConfigSaveResult | undefined> {
		const body: Record<string, Record<string, ConfigValue>> = {};
		for (const [key, value] of Object.entries(this.changes(keys))) {
			const [group, name] = split(key);
			(body[group] ??= {})[name] = value;
		}
		const result = await this.task(id).run(() => admin.config.update(body), 'Saved.');
		if (!result) return undefined;
		this.discard(keys);
		this.adopt(result);
		return result;
	}

	/** Take the configuration the server now holds; unsaved edits are kept. */
	adopt(result: ConfigSaveResult) {
		this.saved = structuredClone(result.config);
		this.restarting ||= result.restart_required;
		this.warnings = result.warnings;
	}
}
