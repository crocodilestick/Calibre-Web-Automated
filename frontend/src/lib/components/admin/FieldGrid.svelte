<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { ConfigValue } from '$lib/api/admin';
	import { humanize } from '$lib/task.svelte';
	import Toggle from './Toggle.svelte';

	// Renders a settings group generically: booleans as toggles, numbers and strings as
	// inputs. Secrets arrive as `<key>_set` and are entered blind; READONLY keys are shown only.
	let {
		values = $bindable(),
		readonly = [],
		labels = {},
		choices = {},
		hints = {}
	}: {
		values: Record<string, ConfigValue>;
		readonly?: string[];
		labels?: Record<string, string>;
		/** Fields shown as a select instead of an input. */
		choices?: Record<string, { value: number; label: string }[]>;
		hints?: Record<string, string>;
	} = $props();

	const keys = $derived(Object.keys(values));
	const label = (k: string) => labels[k] ?? humanize(k.replace(/_set$/, ''));
</script>

<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
	{#each keys as key (key)}
		{@const v = values[key]}
		{#if choices[key]}
			<label class="text-sm">{label(key)}<WikiHelp label={label(key)} />
				<select class="input mt-1" value={v ?? 0} disabled={readonly.includes(key)}
					onchange={(e) => (values[key] = Number(e.currentTarget.value))}>
					{#each choices[key] as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
				</select>
				{#if hints[key]}<span class="mt-1 block text-xs text-subtle">{hints[key]}</span>{/if}
			</label>
		{:else if typeof v === 'boolean' && !key.endsWith('_set')}
			<Toggle bind:checked={() => values[key] as boolean, (c) => (values[key] = c)} label={label(key)} disabled={readonly.includes(key)} />
		{:else if key.endsWith('_set')}
			<label class="text-sm">{label(key)}<WikiHelp label={label(key)} />
				<input class="input mt-1" type="password" autocomplete="off"
					placeholder={v ? 'Stored; type to replace' : 'Not set'}
					oninput={(e) => (values[key.replace(/_set$/, '')] = e.currentTarget.value)} />
			</label>
		{:else if typeof v === 'number'}
			<label class="text-sm">{label(key)}<WikiHelp label={label(key)} />
				<input class="input mt-1" type="number" bind:value={values[key]} disabled={readonly.includes(key)} />
				{#if hints[key]}<span class="mt-1 block text-xs text-subtle">{hints[key]}</span>{/if}
			</label>
		{:else if !(key.replace(/_set$/, '') + '_set' in values && !key.endsWith('_set'))}
			<label class="text-sm">{label(key)}<WikiHelp label={label(key)} />
				<input class="input mt-1" value={v ?? ''} disabled={readonly.includes(key)}
					oninput={(e) => (values[key] = e.currentTarget.value)} />
				{#if hints[key]}<span class="mt-1 block text-xs text-subtle">{hints[key]}</span>{/if}
			</label>
		{/if}
	{/each}
</div>
