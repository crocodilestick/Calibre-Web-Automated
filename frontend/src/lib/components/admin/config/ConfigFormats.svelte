<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { ConfigForm } from '$lib/config-form.svelte';

	// File formats as chips; the server keeps them as one comma-separated text.
	let { form, key, label, hint = '', formats, disabled = false }:
		{ form: ConfigForm; key: string; label: string; hint?: string; formats: string[]; disabled?: boolean } = $props();

	const parse = (text: string) => text.split(',').map((f) => f.trim().toLowerCase()).filter(Boolean);
	const picked = $derived(parse(form.str(key)));
	const stored = $derived(parse(String((form.saved.features as Record<string, unknown>)[key.split('.')[1]] ?? '')));
	// Formats someone added by hand stay in the list.
	const all = $derived([...new Set([...formats, ...stored, ...picked])].sort());

	function toggle(fmt: string) {
		// Keep the stored order, so switching one off and on again isn't a change.
		const next = picked.includes(fmt) ? picked.filter((f) => f !== fmt) : [...picked, fmt];
		const rank = (f: string) => (stored.includes(f) ? stored.indexOf(f) : stored.length + all.indexOf(f));
		form.set(key, next.sort((a, b) => rank(a) - rank(b)).join(','));
	}
</script>

<fieldset {disabled} class={disabled ? 'opacity-60' : ''}>
	<legend class="text-sm">{label}<WikiHelp {label} /></legend>
	{#if hint}<p class="mb-2 text-xs text-subtle">{hint}</p>{/if}
	<div class="flex flex-wrap gap-1.5">
		{#each all as fmt (fmt)}
			{@const on = picked.includes(fmt)}
			<button type="button" class="chip uppercase disabled:cursor-not-allowed {on ? 'border-accent bg-accent-soft text-accent' : ''}"
				aria-pressed={on} onclick={() => toggle(fmt)}>{fmt}</button>
		{/each}
	</div>
</fieldset>
