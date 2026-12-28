<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon, { type IconName } from '$lib/components/Icon.svelte';

	let { icon, title, children }: { icon?: IconName; title?: string; children: Snippet } = $props();
</script>

<span
	class="inline-flex items-center gap-1 rounded-full border border-line bg-surface-2 px-2 py-0.5 text-xs whitespace-nowrap text-muted"
	{title}
>
	{#if icon}<Icon name={icon} size={12} class="shrink-0" />{/if}
	{@render children()}
</span>
