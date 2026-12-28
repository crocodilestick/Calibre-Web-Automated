<script lang="ts">
	// What waits behind a sidebar link: a number, a slowly pulsing dot or nothing (Profile > Visible in the sidebar).
	import { session } from '$lib/state/session.svelte';

	let { count, label, title }: { count: number; label: string; title?: string } = $props();
	const style = $derived(session.user?.sidebar_notices ?? 'count');
</script>

{#if count && style !== 'off'}
	<span class="ml-auto shrink-0 text-xs tabular-nums text-accent" {title}>
		{#if style === 'dot'}
			<span class="block size-2 animate-pulse rounded-full bg-accent motion-reduce:animate-none" aria-hidden="true"></span>
		{:else}
			<span aria-hidden="true">{count}</span>
		{/if}
		<span class="sr-only">{`, ${label}`}</span>
	</span>
{/if}
