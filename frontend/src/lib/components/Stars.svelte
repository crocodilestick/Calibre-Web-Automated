<script lang="ts">
	import { stars } from '$lib/format';
	import Icon from './Icon.svelte';

	let { rating, size = 16 }: { rating: number | null; size?: number } = $props();
	const value = $derived(stars(rating));
</script>

<span class="inline-flex items-center gap-0.5 text-accent" title="{value} of 5 stars">
	{#each [1, 2, 3, 4, 5] as n (n)}
		<span class="relative inline-block" style="width:{size}px;height:{size}px">
			<Icon name="star" {size} class="absolute inset-0 text-surface-3" filled />
			{#if value >= n - 0.5}
				<span class="absolute inset-0 overflow-hidden" style="width:{value >= n ? 100 : 50}%">
					<Icon name="star" {size} filled />
				</span>
			{/if}
		</span>
	{/each}
	<span class="sr-only">{value} of 5 stars</span>
</span>
