<script lang="ts">
	// What the people here think of a book: your own stars and words, then everybody else's.
	import { beforeNavigate } from '$app/navigation';
	import { avatars, readerReviews, REVIEW_MAX, type ReaderReviews } from '$api';
	import ConfirmButton from '$lib/components/shelves/ConfirmButton.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import InlineNote from './InlineNote.svelte';
	import ReviewItem from './ReviewItem.svelte';
	import StarInput from './StarInput.svelte';

	let { bookId, reviews = $bindable() }: { bookId: number; reviews: ReaderReviews } = $props();

	const mine = $derived(reviews.items.find((r) => r.mine));
	const others = $derived(reviews.items.filter((r) => !r.mine));
	const task = new Task();
	let writing = $state(false);
	let draft = $state('');
	let field = $state<HTMLTextAreaElement>();
	/** Somebody else's review an administrator is about to delete. */
	let deleting = $state<number | null>(null);
	let pictures = $state<Record<string, string>>({});

	// Another book, same page. (A reload of the same one keeps what is being written.)
	const current = $derived(bookId);
	$effect(() => {
		void current;
		writing = false;
		deleting = null;
		task.error = '';
	});

	$effect(() => {
		if (others.length || mine?.text) avatars.all().then((r) => (pictures = r.items)).catch(() => {});
	});

	async function change(call: Promise<ReaderReviews>) {
		const id = bookId;
		const now = await task.run(() => call);
		if (now && id === bookId) reviews = now;
		return !!now;
	}

	function write() {
		draft = mine?.text ?? '';
		task.error = '';
		writing = true;
	}

	async function save() {
		if (await change(readerReviews.save(bookId, { text: draft }))) writing = false;
	}

	async function remove() {
		if (await change(readerReviews.remove(bookId))) writing = false;
	}

	$effect(() => {
		if (writing) field?.focus();
	});

	const unsaved = $derived(writing && draft.trim() !== (mine?.text ?? ''));
	beforeNavigate((nav) => {
		if (!unsaved) return;
		if (nav.type === 'leave') nav.cancel(); // the browser asks
		else if (!confirm('Leave without saving your review?')) nav.cancel();
	});
</script>

{#snippet privately()}
	<span class="text-xs text-subtle">Only you can see this.</span>
	<button type="button" class="min-h-11 text-accent hover:underline" disabled={task.busy} onclick={() => change(readerReviews.save(bookId, { shared: true }))}>Share it</button>
{/snippet}

{#snippet sure()}
	<span class="text-danger">Delete this review?</span>
	<button type="button" class="min-h-11 text-danger hover:underline" disabled={task.busy} onclick={() => deleting && change(readerReviews.removeOther(bookId, deleting))}>Yes, delete</button>
	<button type="button" class="min-h-11 text-muted hover:text-fg" disabled={task.busy} onclick={() => (deleting = null)}>Cancel</button>
{/snippet}

{#if writing}
	<div class="py-2">
		<div class="flex flex-wrap items-center gap-x-3">
			<span class="text-sm text-muted transition-opacity [&:has(+[data-grown])]:opacity-0">Your rating</span>
			<StarInput label="Your rating" rating={mine?.rating ?? null} busy={task.busy} onrate={(rating) => change(readerReviews.save(bookId, { rating }))} />
		</div>
		<textarea bind:this={field} bind:value={draft} class="mt-2 min-h-32 w-full resize-y rounded-lg border border-line bg-surface p-3.5 font-text text-[1rem] leading-relaxed text-fg focus:border-accent focus:outline-none" rows="5" maxlength={REVIEW_MAX} aria-label="Your review"></textarea>
		<div class="mt-2 flex flex-wrap items-center justify-between gap-3">
			<p class="text-xs text-subtle">{mine && !mine.shared ? 'Only you can see this.' : 'Shown to everyone here who can open this book.'}</p>
			<div class="flex flex-wrap items-center gap-2">
				{#if mine}<ConfirmButton onconfirm={remove} busy={task.busy} question="Delete your rating and review?">Delete</ConfirmButton>{/if}
				<button type="button" class="btn-ghost min-h-11 px-4" disabled={task.busy} onclick={() => (writing = false)}>Cancel</button>
				<button type="button" class="btn-primary min-h-11 px-5" disabled={task.busy} onclick={save}>Save</button>
			</div>
		</div>
	</div>
{:else if !mine?.text}
	<div class="flex flex-wrap items-center gap-x-4 gap-y-1">
		<span class="font-text text-fg/90 transition-opacity [&:has(+[data-grown])]:opacity-0">{mine?.rating ? 'Your rating' : 'Read it? Rate it.'}</span>
		<StarInput label="Your rating" rating={mine?.rating ?? null} busy={task.busy} onrate={(rating) => change(readerReviews.save(bookId, { rating }))} />
		<button type="button" class="min-h-11 text-sm text-accent hover:underline" onclick={write}>Write a review</button>
		{#if mine}
			<button type="button" class="min-h-11 text-sm text-subtle hover:text-accent" disabled={task.busy} onclick={remove}>Clear</button>
			{#if !mine.shared}{@render privately()}{/if}
		{/if}
	</div>
{/if}
<InlineNote {task} />

{#if others.length || (mine?.text && !writing)}
	<ul class="divide-y divide-line/70">
		{#if mine?.text && !writing}
			<ReviewItem review={mine} picture={pictures[mine.name]} note={mine.shared ? undefined : privately}>
				{#snippet actions()}
					<button type="button" class="min-h-11 px-1 text-accent hover:underline" onclick={write}>Edit</button>
				{/snippet}
			</ReviewItem>
		{/if}
		{#each others as review (review.id)}
			<ReviewItem {review} picture={pictures[review.name]} note={deleting === review.id ? sure : undefined}>
				{#snippet actions()}
					{#if session.can('admin') && deleting !== review.id}
						<button type="button" class="min-h-11 px-1 text-subtle hover:text-danger" onclick={() => (deleting = review.id)}>Delete</button>
					{/if}
				{/snippet}
			</ReviewItem>
		{/each}
	</ul>
{/if}
