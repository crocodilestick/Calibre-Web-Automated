<script lang="ts">
	// The stars under the title: what the readers here think, or calibre's own rating until
	// one of them has rated the book.
	import type { RatingSummary } from '$api';
	import Stars from '$lib/components/Stars.svelte';
	import { dateLocale } from '$lib/i18n';

	let { rating, reviews, onopen }: { rating: number | null; reviews: RatingSummary; onopen?: () => void } = $props();
	const average = $derived(
		((reviews.average ?? 0) / 2).toLocaleString(dateLocale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
	);
</script>

{#snippet words()}{reviews.count === 1 ? `${average} from 1 reader` : `${average} from ${reviews.count} readers`}{/snippet}

{#if reviews.average}
	<span class="inline-flex items-center gap-2">
		<Stars rating={reviews.average} />
		{#if onopen}
			<button type="button" class="-my-3 min-h-11 text-fg underline decoration-line underline-offset-4 hover:text-accent hover:decoration-accent" onclick={onopen}>{@render words()}</button>
		{:else}
			<span class="text-fg">{@render words()}</span>
		{/if}
	</span>
{:else if rating}
	<Stars {rating} />
{/if}
