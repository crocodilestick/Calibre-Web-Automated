<script lang="ts">
	import { selection } from '$lib/state/selection.svelte';
</script>

<button
	type="button"
	class="inline-flex h-9 items-center gap-2 rounded-full border border-line px-4 text-sm text-muted transition-colors hover:text-fg aria-pressed:border-accent aria-pressed:bg-accent-soft aria-pressed:text-accent"
	aria-pressed={selection.active}
	onclick={() => (selection.active ? selection.exit() : selection.start())}
>
	<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
		<rect x="3" y="3" width="18" height="18" rx="3" />{#if selection.active}<path d="M8 12l3 3 5-6" />{/if}
	</svg>
	{selection.active ? 'Done' : 'Select'}
</button>
