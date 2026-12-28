<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { CONFIG_NUMBERS, type ConfigForm } from '$lib/config-form.svelte';

	let { form, key, label, hint = '', placeholder = '', disabled = false }:
		{ form: ConfigForm; key: string; label: string; hint?: string; placeholder?: string; disabled?: boolean } = $props();
	const spec = $derived(CONFIG_NUMBERS[key]);
	const error = $derived(form.errors[key]);
</script>

<label class="block text-sm {disabled ? 'opacity-60' : ''}">
	<span class="block">{label}<WikiHelp {label} /></span>
	<input class="input mt-1 block w-32" type="number" name={key} min={spec.min} max={spec.max} {placeholder} {disabled}
		aria-invalid={!!error} value={form.str(key)} oninput={(e) => form.set(key, e.currentTarget.value)} />
	{#if error}
		<span class="mt-1 block text-xs text-danger">{error}</span>
	{:else if hint}
		<span class="mt-1 block text-xs text-subtle">{hint}</span>
	{/if}
</label>
