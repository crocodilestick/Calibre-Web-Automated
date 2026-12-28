<script lang="ts">
	import { base } from '$app/paths';
	import { libraries, type BookListItem } from '$api';
	import { joinNames, seriesIndex } from '$lib/format';
	import { pullOff } from '$lib/pull-off';
	import { colorsFor, surname } from '$lib/spines';
	import { selection } from '$lib/state/selection.svelte';
	import { session } from '$lib/state/session.svelte';
	import Cover from './Cover.svelte';
	import Icon from './Icon.svelte';
	import ReadingStrip from './ReadingStrip.svelte';
	import SelectMark from './selection/SelectMark.svelte';

	let { book, eager = false }: { book: BookListItem; eager?: boolean } = $props();

	// In selection mode a tap picks the book instead of opening it.
	const selecting = $derived(selection.active);
	const picked = $derived(selecting && selection.has(book.id));
	let face = $state<HTMLElement>();
	function onclick(e: MouseEvent) {
		if (selecting) return selection.click(book.id, e);
		// Shift-click starts selecting with this book (like a file manager).
		if (e.shiftKey && e.button === 0 && session.loggedIn) {
			e.preventDefault();
			selection.start();
			selection.click(book.id);
			return;
		}
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !face) return;
		e.preventDefault();
		const [bg, fg] = colorsFor(book.id, book.title);
		pullOff(face, {
			href: `${base}/book/${book.id}`,
			cover: book.cover_url ? book.cover_url.replace(/\/sm(?=\?|$)/, '/md') : null,
			title: book.title,
			author: surname(book.authors),
			bg,
			fg,
			band: fg,
			from: 'cover'
		});
	}

	// In All books or somebody else's library: put it into yours without opening it.
	let adding = $state(false);
	let added = $state(false);
	let failed = $state(false);
	const missing = $derived(book.mine === false && !selecting && !!session.myLibrary);
	async function addToMine() {
		if (adding || added || !session.myLibrary) return;
		adding = true;
		failed = false;
		try {
			await libraries.add([book.id], [session.myLibrary.id]);
			added = true;
		} catch {
			failed = true;
		} finally {
			adding = false;
		}
	}
	const label = $derived(`${book.title}${book.authors.length ? ` by ${book.authors.join(', ')}` : ''}`);
</script>

<div class="relative w-full">
<svelte:element
	this={selecting ? 'button' : 'a'}
	type={selecting ? 'button' : undefined}
	role={selecting ? 'button' : 'link'}
	href={selecting ? undefined : `${base}/book/${book.id}`}
	aria-pressed={selecting ? picked : undefined}
	aria-label={selecting ? `Select ${label}` : undefined}
	{onclick}
	class="group flex w-full flex-col gap-2 text-left focus-visible:outline-offset-4"
	data-sveltekit-preload-data={selecting ? undefined : 'hover'}
>
	<div
		bind:this={face}
		class="relative rounded-[3px] transition-transform duration-150 group-hover:-translate-y-1.5 {picked
			? '-translate-y-1.5 outline-[3px] outline-offset-2 outline-accent outline-solid'
			: ''}"
	>
		<Cover
			src={book.cover_url}
			srcset={book.cover_srcset}
			alt={label}
			title={book.title}
			author={book.authors[0] ?? ''}
			seed={book.id}
			{eager}
		/>
		{#if book.read_status === 'finished'}
			<span
				class="absolute -top-1.5 right-3 h-8 w-3.5 bg-accent [clip-path:polygon(0_0,100%_0,100%_100%,50%_78%,0_100%)]"
				title="Read"
			><span class="sr-only">Read</span></span>
		{:else if book.read_status === 'in_progress'}
			<ReadingStrip progress={book.progress} />
		{/if}
		{#if selecting}<SelectMark on={picked} />{/if}
	</div>
</svelte:element>
{#if missing}
	{@const text = added ? 'In my library' : failed ? 'That didn’t work. Try again' : 'Add to my library'}
	<button
		type="button"
		class="absolute top-1.5 left-1.5 grid size-8 place-items-center rounded-full border shadow-card {added
			? 'border-accent bg-accent text-accent-fg'
			: failed
				? 'border-danger bg-surface text-danger'
				: 'border-line bg-surface/95 text-fg hover:border-accent hover:text-accent'}"
		title={text}
		aria-label="{text}: {book.title}"
		aria-busy={adding}
		onclick={addToMine}
	>
		<Icon name={added ? 'check' : 'plus'} size={16} />
	</button>
{/if}
</div>
