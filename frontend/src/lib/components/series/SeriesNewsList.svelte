<script lang="ts">
	// "Next in your series" on the Upcoming page.
	import { untrack } from 'svelte';
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, seriesNews, type SeriesNews, type SeriesWhich } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { session } from '$lib/state/session.svelte';
	import NextBooks from './NextBooks.svelte';

	let { news }: { news: SeriesNews } = $props();

	const WHICH: { value: SeriesWhich; label: string }[] = [
		{ value: 'all', label: 'All series' },
		{ value: 'read', label: 'Series I’ve read from' },
		{ value: 'follow', label: 'Series I follow' }
	];

	// Seen now; the marks stay until you leave the page.
	const fresh = untrack(() => news.items.filter((n) => n.new).map((n) => n.id));
	const seen = fresh.length
		? seriesNews
				.seen()
				.then(() => session.user && (session.user.series_news = 0))
				.catch(() => {})
		: null;

	let all = $state(false);
	let error = $state('');
	/** Announced long ago and without a date: folded away. */
	const quiet = $derived(news.items.filter((n) => !n.release_date && !fresh.includes(n.id)));
	const shown = $derived(all || quiet.length < 2 ? news.items : news.items.filter((n) => !quiet.includes(n)));

	const reload = () => invalidate('app:upcoming');
	async function choose(which: SeriesWhich) {
		error = '';
		try {
			await seen; // both are saved in the same place
			await seriesNews.choose(which);
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		}
		await reload();
	}
</script>

{#if news.checked || news.problem || news.items.length}
	<section class="mb-12 max-w-3xl" aria-labelledby="next-in-series">
		<div class="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
			<h2 id="next-in-series" class="eyebrow">Next in your series</h2>
			<select class="input w-auto" aria-label="Which series to show" value={news.which} onchange={(e) => choose(e.currentTarget.value as SeriesWhich)}>
				{#each WHICH as w (w.value)}<option value={w.value}>{w.label}</option>{/each}
			</select>
		</div>
		{#if error}<Notice kind="error">{error}</Notice>{/if}
		<NextBooks items={shown} {fresh} label="Next in your series" onchanged={reload} />
		{#if quiet.length > 1}
			<button type="button" class="btn-ghost mt-2" aria-expanded={all} onclick={() => (all = !all)}>{all ? 'Hide the ones without a date' : `${quiet.length} more with no date yet`}</button>
		{/if}
		{#if !news.items.length && !news.problem}
			<p class="border-y border-line py-6 text-sm text-muted">
				{news.which === 'follow' ? 'No new books announced. Open a series and switch on “Tell me about new books” to follow it.' : 'No new books announced.'}
			</p>
		{/if}
		{#if news.problem === 'token'}
			<p class="mt-2 text-sm text-muted">CWA needs a Hardcover token to find the next books in your series. <a class="text-accent hover:underline" href="{base}/admin/metadata">Add one in the metadata settings</a></p>
		{:else if news.problem === 'off'}
			<p class="mt-2 text-sm text-muted">Hardcover is switched off, so CWA can’t find the next books in your series. <a class="text-accent hover:underline" href="{base}/admin/metadata">Open the metadata settings</a></p>
		{:else if news.problem === 'answer'}
			<p class="mt-2 text-sm text-muted">Hardcover didn’t answer the last time. CWA asks again within a few hours.</p>
		{/if}
	</section>
{/if}
