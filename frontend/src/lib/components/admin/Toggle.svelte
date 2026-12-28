<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	let {
		checked = $bindable(false),
		label,
		hint = '',
		disabled = false
	}: { checked?: boolean; label: string; hint?: string; disabled?: boolean } = $props();
</script>

<label class="flex cursor-pointer items-start justify-between gap-4 py-2 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-60">
	<span class="min-w-0">
		<span class="block text-sm">{label}<WikiHelp {label} /></span>
		{#if hint}<span class="block text-xs text-subtle">{hint}</span>{/if}
	</span>
	<input type="checkbox" class="peer sr-only" bind:checked {disabled} />
	<span
		aria-hidden="true"
		class="relative mt-0.5 h-5 w-9 shrink-0 rounded-full bg-surface-3 transition-colors peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-focus after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-fg after:transition-transform peer-checked:after:translate-x-4 peer-checked:after:bg-accent-fg"
	></span>
</label>
