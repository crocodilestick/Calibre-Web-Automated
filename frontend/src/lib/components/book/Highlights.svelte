<script lang="ts">
	// The signed-in reader's highlights in this book, from the web reader, KOReader, a Kobo and
	// apps on the sync API.
	import { base } from '$app/paths';
	import { koreader, type Highlight } from '$api';
	import { quoteText } from '$lib/highlight-text';

	let { bookId, items, wide = false }: { bookId: number; items: Highlight[]; wide?: boolean } = $props();

	const SHOWN = 5;
	let all = $state(false);
	const current = $derived(bookId);
	$effect(() => {
		void current;
		all = false;
	});

	const visible = $derived(all ? items : items.slice(0, SHOWN));
	const where = (h: Highlight) =>
		[h.chapter, h.page ? `page ${h.page}` : null, multiSource ? h.source : null].filter(Boolean).join(' · ');
	const sources = $derived([...new Set(items.map((h) => h.source ?? 'KOReader'))]);
	const multiSource = $derived(sources.length > 1);
</script>

<section aria-labelledby="highlights-heading">
	<div class="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
		<h2 id="highlights-heading" class="eyebrow">Your highlights · {items.length}</h2>
		<div class="flex items-baseline gap-3 text-xs text-subtle">
			<a class="hover:text-accent" href="{base}/settings/koreader/manual#highlights">From {sources.join(' and ')}</a>
			<span aria-hidden="true">·</span>
			<span id="highlights-export-label">Export</span>
			<a class="font-medium hover:text-accent" href={koreader.highlightExportUrl('md', bookId)} download
				aria-describedby="highlights-export-label" title="Download these highlights as Markdown">Markdown</a>
			<a class="font-medium hover:text-accent" href={koreader.highlightExportUrl('csv', bookId)} download
				aria-describedby="highlights-export-label" title="Download these highlights as a spreadsheet (CSV)">CSV</a>
		</div>
	</div>
	<ol class="flex flex-col gap-5">
		{#each visible as h, i (i)}
			<li class="border-l-2 border-accent/50 pl-4">
				<blockquote class="prose-book whitespace-pre-line {wide ? 'text-[1.05rem]' : 'text-[1rem]'} leading-relaxed text-fg/90">{quoteText(h.text)}</blockquote>
				{#if h.note}<p class="mt-1.5 text-sm text-fg/75 italic whitespace-pre-line">{h.note}</p>{/if}
				{#if where(h)}<p class="mt-1 text-xs text-subtle">{where(h)}</p>{/if}
			</li>
		{/each}
	</ol>
	{#if items.length > SHOWN}
		<button class="btn-ghost mt-4 min-h-11 px-3 text-sm" onclick={() => (all = !all)} aria-expanded={all}>
			{all ? 'Show fewer' : `Show all ${items.length}`}
		</button>
	{/if}
</section>
