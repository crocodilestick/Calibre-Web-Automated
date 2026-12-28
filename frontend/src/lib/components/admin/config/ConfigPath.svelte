<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { ConfigForm } from '$lib/config-form.svelte';
	import PathPicker from '../PathPicker.svelte';

	// A path on the server: type it, or browse for it.
	let { form, key, label, hint = '', folder = false, placeholder = '' }:
		{ form: ConfigForm; key: string; label: string; hint?: string; folder?: boolean; placeholder?: string } = $props();
	let browsing = $state(false);
	const id = $props.id();
</script>

<div class="text-sm" data-setting>
	<label for={id}>{label}</label><WikiHelp {label} />
	<div class="mt-1 flex gap-2">
		<input {id} class="input min-w-0 flex-1 font-mono" name={key} autocomplete="off" spellcheck="false" {placeholder}
			value={form.str(key)} oninput={(e) => form.set(key, e.currentTarget.value)} />
		<button type="button" class="btn-outline shrink-0" aria-label="Browse for {label}" onclick={() => (browsing = true)}>Browse</button>
	</div>
	{#if hint}<p class="mt-1 text-xs text-subtle">{hint}</p>{/if}
</div>
<PathPicker bind:open={browsing} title="Choose: {label}" start={form.str(key)} {folder} onpick={(path) => form.set(key, path)} />
