<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { ConfigForm } from '$lib/config-form.svelte';

	let { form, key, label, hint = '', disabled = false }:
		{ form: ConfigForm; key: string; label: string; hint?: string; disabled?: boolean } = $props();
</script>

<label class="block text-sm {disabled ? 'opacity-60' : ''}">
	<span class="block">{label}<WikiHelp {label} /></span>
	<input class="input mt-1" type="password" name={key} autocomplete="new-password" {disabled}
		placeholder={form.clearsSecret(key) ? 'Removed when you save' : form.hasSecret(key) ? 'Stored; type to replace' : 'Not set'}
		value={form.str(key)} oninput={(e) => form.set(key, e.currentTarget.value)} />
	{#if hint}<span class="mt-1 block text-xs text-subtle">{hint}</span>{/if}
</label>
{#if form.hasSecret(key) && !form.clearsSecret(key)}
	<button type="button" class="mt-1 text-xs text-muted hover:text-ink" {disabled} aria-label="Remove {label}" onclick={() => form.clearSecret(key)}>Remove</button>
{/if}
