<script lang="ts">
	// The libraries a book is in, on its page: add it to yours or put it into others.
	// Taking it out is behind Remove (RemoveDialog).
	import { invalidateAll } from '$app/navigation';
	import { libraries, type BookDetail, type LibraryTarget } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { libraryLabel } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import InlineNote from './InlineNote.svelte';

	let { book }: { book: BookDetail } = $props();

	const task = new Task();
	let choosing = $state(false);

	const mine = $derived(session.myLibrary);
	const inside = $derived(new Set(book.in_libraries.map((l) => l.id)));
	const targets = $derived(session.user?.library_targets ?? []);
	const others = $derived(targets.filter((t) => t.kind !== 'own' && !inside.has(t.id)));

	async function add(t: LibraryTarget) {
		const r = await task.run(() => libraries.add([book.id], [t.id]));
		if (!r) return;
		task.done = r.offered.length ? `${t.name} will be asked.` : t.kind === 'own' ? 'In your library.' : `Added to ${t.name}.`;
		await invalidateAll();
	}
</script>

{#if targets.length}
	<section aria-label="Libraries" class="mt-6 border-t border-line pt-5">
		<h2 class="eyebrow mb-3">{targets.some((t) => t.kind !== 'own') ? 'Libraries' : 'My library'}</h2>
		{#if mine && !inside.has(mine.id)}
			<button type="button" class="btn-brass mb-3 w-full px-3" disabled={task.busy} onclick={() => add(mine)}>
				<Icon name="plus" size={15} />{task.busy ? 'Adding…' : 'Add to my library'}
			</button>
		{/if}
		{#if book.in_libraries.length}
			<ul class="flex flex-wrap gap-2" aria-label="In these libraries">
				{#each book.in_libraries as l (l.id)}
					<li class="chip px-3 py-1 text-sm">{libraryLabel(l)}</li>
				{/each}
			</ul>
		{/if}
		{#if others.length}
			<button type="button" class="mt-3 text-sm text-accent hover:underline" aria-expanded={choosing} onclick={() => (choosing = !choosing)}>
				Add to another library
			</button>
			{#if choosing}
				<ul class="mt-2 flex flex-wrap gap-2">
					{#each others as t (t.id)}
						<li>
							<button type="button" class="chip gap-1.5 px-3 py-1 text-sm hover:border-accent hover:text-accent" disabled={task.busy} onclick={() => add(t)}>
								<Icon name="plus" size={13} />{t.name}{#if t.asks}<span class="text-xs text-subtle">asks first</span>{/if}
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
		<InlineNote task={task} />
		{#if book.added_by}<p class="mt-3 text-xs text-subtle">Added to CWA by {book.added_by}</p>{/if}
	</section>
{/if}
