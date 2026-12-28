import type { Task } from '$lib/task.svelte';

/**
 * What a settings section and its fields need from a form, whichever settings are behind
 * it: CwaForm (CWA's automation settings) or ConfigForm (the server's configuration).
 */
export interface SettingsForm<Result = unknown> {
	errors: Record<string, string>;
	bool(key: string): boolean;
	str(key: string): string;
	set(key: string, value: string | boolean): unknown;
	/** Unsaved values among these keys. */
	changes(keys: string[]): Record<string, unknown>;
	blocked(keys: string[]): boolean;
	nonDefault(keys: string[]): string[];
	restoreDefaults(keys: string[]): void;
	discard(keys: string[]): void;
	task(id: string): Task;
	save(id: string, keys: string[]): Promise<Result | undefined>;
}
