<script lang="ts">
	import { browse, type AuthorInfo } from '$api';

	let { id }: { id: string } = $props();

	let info = $state<AuthorInfo | null>(null);
	let loading = $state(true);
	let failed = $state(false);

	// Fetched after the books so a slow Goodreads never holds up the page.
	$effect(() => {
		const ctrl = new AbortController();
		const authorId = id;
		loading = true;
		failed = false;
		info = null;
		browse
			.authorInfo(authorId, { signal: ctrl.signal })
			.then((r) => (info = r))
			.catch((e) => {
				if (!ctrl.signal.aborted) failed = true;
				void e;
			})
			.finally(() => {
				if (!ctrl.signal.aborted) loading = false;
			});
		return () => ctrl.abort();
	});

	const hasContent = $derived(!!info && (!!info.about_html || !!info.image_url || info.other_books.length > 0));
</script>

{#if loading}
	<div class="mb-8 flex items-center gap-4" aria-busy="true" aria-label="Loading author details">
		<div class="h-24 w-20 shrink-0 animate-pulse rounded-sm bg-surface-2"></div>
		<div class="flex-1 space-y-2">
			<div class="h-3 w-2/3 animate-pulse rounded bg-surface-2"></div>
			<div class="h-3 w-1/2 animate-pulse rounded bg-surface-2"></div>
		</div>
	</div>
{:else if failed}
	<p class="mb-6 text-sm text-muted">Author details couldn’t be loaded.</p>
{:else if info?.enabled && hasContent}
	<section class="mb-10" aria-label="About {info.name}">
		<div class="flex flex-col gap-5 sm:flex-row sm:items-start">
			{#if info.image_url}
				<img
					src={info.image_url}
					alt={info.name}
					loading="lazy"
					referrerpolicy="no-referrer"
					class="h-36 w-28 shrink-0 rounded-sm object-cover shadow-[0_6px_18px_rgb(0_0_0/0.45)] ring-1 ring-accent/40"
				/>
			{/if}
			<div class="min-w-0 flex-1">
				<p class="eyebrow mb-2">About the author</p>
				{#if info.about_html}
					<div class="prose-book max-w-prose text-[1.05rem] leading-relaxed text-fg/85 break-words">
						{@html info.about_html}
					</div>
				{:else}
					<p class="text-muted">No biography available.</p>
				{/if}
				{#if info.link}
					<p class="mt-3 text-xs text-subtle">
						via <a href={info.link} target="_blank" rel="noopener noreferrer" class="text-accent hover:underline">Goodreads</a>
					</p>
				{/if}
			</div>
		</div>

		{#if info.other_books.length}
			<h2 class="mt-8 mb-3 font-serif text-2xl">More by {info.name}</h2>
			<div class="ns ns-shelf mx-1.5 !pb-4">
			<ul class="flex gap-4 overflow-x-auto pb-1" aria-label="Other books on Goodreads">
				{#each info.other_books as book, i (i)}
					<li class="w-24 shrink-0">
						<a
							href={book.url ?? undefined}
							target="_blank"
							rel="noopener noreferrer"
							class="group block"
							title={book.title ?? ''}
						>
							{#if book.image_url}
								<img
									src={book.image_url}
									alt=""
									loading="lazy"
									referrerpolicy="no-referrer"
									class="h-36 w-24 rounded-sm object-cover shadow-[0_4px_12px_rgb(0_0_0/0.4)] transition-transform group-hover:-translate-y-1"
								/>
							{:else}
								<div class="flex h-36 w-24 items-end rounded-sm bg-surface-2 p-2 text-xs text-muted">Goodreads</div>
							{/if}
							<span class="mt-1.5 line-clamp-2 text-xs text-muted group-hover:text-accent">{book.title}</span>
						</a>
					</li>
				{/each}
			</ul>
			</div>
		{/if}
	</section>
{/if}
