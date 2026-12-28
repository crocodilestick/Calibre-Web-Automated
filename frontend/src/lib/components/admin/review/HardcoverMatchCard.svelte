<script lang="ts">
	// One book the Hardcover lookup wasn't sure about, with the Hardcover books it could be.
	import { base } from '$app/paths';
	import type { HardcoverCandidate, HardcoverMatch } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import { matchNotes } from './labels';

	let {
		match,
		disabled = false,
		working = null,
		onaccept,
		onreject
	}: {
		match: HardcoverMatch;
		disabled?: boolean;
		/** What is being saved: a candidate's id, or "reject". */
		working?: string | null;
		onaccept: (c: HardcoverCandidate) => void;
		onreject: () => void;
	} = $props();

	const titleId = $derived(`hardcover-match-${match.id}`);
	const tone = (n: number) => (n >= 0.85 ? 'text-success' : n >= 0.7 ? 'text-accent' : 'text-muted');
	const people = (names: string[]) => (names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : names.join(', '));
	const facts = (c: HardcoverCandidate) =>
		[c.series && `${c.series}${c.series_index ? ` #${Number(c.series_index) || c.series_index}` : ''}`, c.published_date?.slice(0, 4)].filter(Boolean).join(' · ');
</script>

<li class="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5" aria-labelledby={titleId}>
	<div class="flex flex-wrap items-start gap-x-4 gap-y-3 sm:flex-nowrap">
		<a href="{base}/book/{match.book_id}" class="w-14 shrink-0" tabindex="-1" aria-hidden="true">
			<Cover src={match.book?.cover_url ?? null} srcset={match.book?.cover_srcset} alt="" title={match.book_title} author={match.book_authors} seed={match.book_id} />
		</a>
		<div class="min-w-0 flex-1">
			<p class="eyebrow">In your library</p>
			<h3 id={titleId} class="mt-0.5 font-serif text-lg leading-tight break-words sm:text-xl">
				<a class="hover:text-accent" href="{base}/book/{match.book_id}">{match.book_title}</a>
			</h3>
			<p class="text-sm break-words text-muted">{match.book_authors}</p>
			{#if !match.book}<p class="mt-1 text-xs text-danger">Book no longer in the library</p>{/if}
		</div>
		<button class="btn-outline w-full shrink-0 sm:w-auto" {disabled} aria-describedby={titleId} onclick={onreject}>
			{working === 'reject' ? 'Rejecting…' : 'None of these'}
		</button>
	</div>

	{#if match.candidates.length}
		<ul class="mt-4 grid grid-cols-1 gap-3 border-t border-line pt-4 sm:grid-cols-2 xl:grid-cols-3" aria-label="Possible matches on Hardcover">
			{#each match.candidates as c, i (c.id)}
				{@const { warning, notes } = matchNotes(c.reason)}
				<li class="flex flex-col rounded-md border border-line bg-surface-2 p-3">
					<div class="flex flex-1 gap-3">
						<div class="w-16 shrink-0">
							<Cover src={c.cover_url} alt="" title={c.title} author={c.authors[0] ?? ''} seed={match.book_id * 10 + i} />
						</div>
						<div class="min-w-0 flex-1">
							<h4 class="line-clamp-3 font-serif text-base leading-tight break-words" title={c.title}>{c.title}</h4>
							<p class="mt-0.5 line-clamp-2 text-sm text-muted" title={c.authors.join(', ')}>{c.authors.length ? people(c.authors) : 'No author listed'}</p>
							{#if facts(c)}<p class="line-clamp-2 text-xs text-subtle">{facts(c)}</p>{/if}
							{#if warning}<p class="mt-2 w-fit border-l-[3px] border-accent bg-accent-soft px-2 py-0.5 text-xs">{warning}</p>{/if}
							{#if notes}<p class="mt-1.5 text-xs text-subtle">{notes}</p>{/if}
						</div>
					</div>
					<div class="mt-3 flex items-center gap-3 border-t border-line pt-3 text-sm">
						{#if c.confidence !== null}
							<span class="mr-auto font-medium tabular-nums {tone(c.confidence)}">{Math.round(c.confidence * 100)}%<span class="sr-only"> sure</span></span>
						{/if}
						{#if c.url?.startsWith('https://')}
							<a class="text-accent hover:underline" href={c.url} target="_blank" rel="noopener noreferrer" aria-label="View {c.title} on Hardcover">View ↗</a>
						{/if}
						<button class="btn-brass" {disabled} aria-label="Accept {c.title}{c.authors.length ? ` by ${people(c.authors)}` : ''}" onclick={() => onaccept(c)}>
							{working === c.id ? 'Saving…' : 'Accept'}
						</button>
					</div>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="mt-4 border-t border-line pt-4 text-sm text-muted">No candidates were stored for this book.</p>
	{/if}
</li>
