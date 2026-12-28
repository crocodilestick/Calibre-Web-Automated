<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { ConfigForm } from '$lib/config-form.svelte';

	let { form, key, label, hint = '', placeholder = '', mono = false, disabled = false }:
		{ form: ConfigForm; key: string; label: string; hint?: string; placeholder?: string; mono?: boolean; disabled?: boolean } = $props();
</script>

<label class="block text-sm {disabled ? 'opacity-60' : ''}">
	<span class="block">{label}<WikiHelp {label} /></span>
	<input class="input mt-1 {mono ? 'font-mono' : ''}" name={key} autocomplete="off" spellcheck="false" {placeholder} {disabled}
		value={form.str(key)} oninput={(e) => form.set(key, e.currentTarget.value)} />
	{#if hint}<span class="mt-1 block text-xs text-subtle">{hint}</span>{/if}
</label>
