<script lang="ts">
	import { ApiError, search, type BookDownload, type BookListItem } from '$api';
	import { requestName } from '$lib/downloads';

	// Which library book a request by title is about. Mounted while open.
	let {
		request,
		onpick,
		onclose
	}: { request: BookDownload; onpick: (d: BookDownload, bookId: number) => void; onclose: () => void } = $props();

	let dialog = $state<HTMLDialogElement>();
	// svelte-ignore state_referenced_locally
	let query = $state(request.title);
	let hits = $state<BookListItem[]>([]);
	let looked = $state(false);
	let error = $state('');

	$effect(() => dialog?.showModal());
	$effect(() => {
		const q = query.trim();
		const stop = new AbortController();
		const timer = setTimeout(async () => {
			try {
				hits = q ? (await search.simple(q, { per_page: 8 }, { signal: stop.signal, wholeLibrary: true })).items : [];
				looked = !!q;
				error = '';
			} catch (e) {
				if (!stop.signal.aborted) error = e instanceof ApiError ? e.message : 'Could not reach the server.';
			}
		}, 250);
		return () => {
			clearTimeout(timer);
			stop.abort();
		};
	});

	function pick(book: BookListItem) {
		dialog?.close();
		onpick(request, book.id);
	}
</script>

<dialog bind:this={dialog} {onclose} aria-label="Pick the book"
	class="m-auto w-[min(30rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60">
	<div class="p-5">
		<h2 class="font-serif text-xl">Which book is “{requestName(request)}”?</h2>
		<p class="mt-1 text-sm text-muted">New books with the same title and author are matched by themselves. Pick one here when that didn’t work.</p>
		<input class="input mt-4" type="search" bind:value={query} aria-label="Search the library" />
		{#if error}<p class="mt-3 text-sm text-danger" role="alert">{error}</p>{/if}
		<ul class="mt-3 max-h-72 divide-y divide-line overflow-y-auto border-y border-line" aria-label="Library books">
			{#each hits as b (b.id)}
				<li>
					<button class="w-full px-1 py-2.5 text-left hover:text-accent" onclick={() => pick(b)}>
						<span class="font-serif text-lg leading-tight">{b.title}</span>
						<span class="text-sm text-muted"> · {b.authors.join(', ')}</span>
					</button>
				</li>
			{:else}
				<li class="py-3 text-sm text-muted">{looked ? 'Nothing in the library matches.' : 'Searching…'}</li>
			{/each}
		</ul>
		<div class="mt-5 flex justify-end"><button class="btn-ghost" onclick={() => dialog?.close()}>Cancel</button></div>
	</div>
</dialog>
