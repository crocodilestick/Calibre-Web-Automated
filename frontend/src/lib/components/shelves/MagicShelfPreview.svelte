<script lang="ts">
	import { base } from '$app/paths';
	import { shelves, type MagicShelfPreview, type MagicShelfRuleGroup } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { cleanGroup, validateGroup } from './rules';

	// Live preview of unsaved rules: re-run (debounced) whenever they change and are complete.
	let { rules, shelfId }: { rules: MagicShelfRuleGroup; shelfId?: number } = $props();

	let result = $state<MagicShelfPreview | null>(null);
	let error = $state('');
	let busy = $state(false);
	let runs = 0;

	const snapshot = $derived(JSON.stringify(rules));
	const problem = $derived(validateGroup(JSON.parse(snapshot)));

	async function run(signal?: AbortSignal) {
		const id = ++runs;
		busy = true;
		error = '';
		try {
			const res = await shelves.magic.preview(cleanGroup(JSON.parse(snapshot)), shelfId, { signal });
			if (id === runs) result = res;
		} catch (e) {
			if (signal?.aborted) return;
			if (id === runs) error = e instanceof Error ? e.message : 'Preview failed.';
		} finally {
			if (id === runs) busy = false;
		}
	}

	$effect(() => {
		void snapshot;
		if (problem) return;
		const ctrl = new AbortController();
		const timer = setTimeout(() => run(ctrl.signal), 450);
		return () => {
			clearTimeout(timer);
			ctrl.abort();
		};
	});

	const more = $derived(result ? result.count - result.books.length : 0);
</script>

<section class="rounded-xl border border-line bg-surface-2/40 p-4" aria-live="polite" aria-busy={busy}>
	<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
		<span class="eyebrow">Preview</span>
		{#if problem}
			<span class="text-sm text-muted">{problem.replace(/\.$/, '')} to see what matches.</span>
		{:else if error}
			<span class="text-sm text-danger">{error}</span>
		{:else if result}
			<span class="font-serif text-2xl leading-none {busy ? 'opacity-50' : ''}" data-testid="preview-count">
				{result.count.toLocaleString()}
			</span>
			<span class="text-sm text-muted">{result.count === 1 ? 'book matches' : 'books match'}{busy ? ' …' : ''}</span>
		{:else}
			<span class="text-sm text-muted">Checking the library…</span>
		{/if}
		{#if !problem}
			<button
				type="button"
				class="btn-ghost ml-auto min-h-8 px-2 py-1 text-xs"
				onclick={() => run()}
				disabled={busy}
				title="Run the rules again"
			>
				<Icon name="search" size={14} /> Preview rules
			</button>
		{/if}
	</div>

	{#if !problem && result}
		{#if result.books.length}
			<div class="mt-4 {busy ? 'opacity-60' : ''} transition-opacity">
				<ul class="flex items-end gap-2 overflow-x-auto px-1 pb-0" aria-label="Newest matching books">
					{#each result.books as book (book.id)}
						<li class="w-16 shrink-0 sm:w-[4.5rem]">
							<a href="{base}/books/{book.id}" target="_blank" rel="noopener" title="{book.title} · {book.authors.join(', ')}">
								<Cover
									src={book.cover_url}
									srcset={book.cover_srcset}
									alt={book.title}
									title={book.title}
									author={book.authors[0] ?? ''}
									seed={book.id}
									class="shadow-md"
								/>
							</a>
						</li>
					{/each}
					{#if more > 0}
						<li class="grid aspect-[2/3] w-16 shrink-0 place-items-center rounded-md border border-dashed border-line text-center text-xs text-muted sm:w-[4.5rem]">
							+{more.toLocaleString()}<br />more
						</li>
					{/if}
				</ul>
				<div class="plank"></div>
				<p class="mt-3 text-xs text-subtle">Newest additions first. Nothing changes until you save.</p>
			</div>
		{:else}
			<p class="mt-3 text-sm text-muted">No book matches these rules yet. The shelf still saves and fills up as matching books arrive.</p>
		{/if}
	{/if}
</section>
