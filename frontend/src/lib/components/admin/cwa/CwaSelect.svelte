<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { SettingsForm } from '$lib/settings-form';
	import type { Choice } from '$lib/cwa-settings';

	let { form, key, label, options, hint = '', disabled = false }:
		{ form: SettingsForm; key: string; label: string; options: Choice[]; hint?: string; disabled?: boolean } = $props();
	const current = $derived(options.find((o) => o.value === form.str(key)));
</script>

<label class="block text-sm">
	<span class="block">{label}<WikiHelp {label} /></span>
	<select class="input mt-1" name={key} {disabled} value={form.str(key)} onchange={(e) => form.set(key, e.currentTarget.value)}>
		{#each options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
	</select>
	{#if current?.hint || hint}<span class="mt-1 block text-xs text-subtle">{current?.hint ?? hint}</span>{/if}
</label>
