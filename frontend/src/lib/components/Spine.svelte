<script lang="ts">
	import { base } from '$app/paths';
	import type { BookListItem } from '$api';
	import { highlight, matches } from '$lib/highlight';
	import { pullOff } from '$lib/pull-off';
	import { spineArt, type SpineArt } from '$lib/spine-art';
	import { spineStyle, spineWidth } from '$lib/state/view.svelte';
	import { isUprightSpine, spineFor, surname } from '$lib/spines';
	import { selection } from '$lib/state/selection.svelte';
	import { session } from '$lib/state/session.svelte';
	import ReadingStrip from './ReadingStrip.svelte';
	import SelectMark from './selection/SelectMark.svelte';

	let {
		book,
		scale = 1,
		dim = false,
		words = [],
		selectable = true,
		fromCover = false
	}: {
		book: BookListItem;
		scale?: number;
		dim?: boolean;
		words?: string[];
		selectable?: boolean;
		/** Colour the spine from the book's own cover instead of the house palette. */
		fromCover?: boolean;
	} = $props();

	// In selection mode a tap picks the book instead of opening it.
	const selecting = $derived(selectable && selection.active);
	const picked = $derived(selecting && selection.has(book.id));

	// With search words, spines whose title or author match are lit; the rest sit in shadow.
	const titleParts = $derived(highlight(book.title, words));
	const lit = $derived(
		words.length > 0 && (titleParts.some((p) => p.hit) || book.authors.some((a) => matches(a, words)))
	);
	const shaded = $derived(dim || (words.length > 0 && !lit));

	const author = $derived(surname(book.authors));
	const upright = $derived(isUprightSpine(book.title, author));
	const look = $derived(spineFor(book.id, book.title, scale, spineWidth.pagesOf(book)));

	// Artwork cut from the cover (trial styles), drawn once per cover, style and size.
	const artStyle = $derived(fromCover ? spineStyle.value : null);
	let art = $state<SpineArt | null>(null);
	$effect(() => {
		const url = artStyle ? book.cover_url : null;
		art = null;
		if (!url || !artStyle) return;
		let live = true;
		spineArt(url, artStyle, look.width, look.height).then((a) => live && (art = a));
		return () => (live = false);
	});

	const bg = $derived(art?.bg ?? look.bg);
	const fg = $derived(art?.ink ?? look.fg);

	let el = $state<HTMLElement>();
	function open(e: MouseEvent) {
		// Shift-click starts selecting with this book (like a file manager).
		if (e.shiftKey && e.button === 0 && selectable && session.loggedIn) {
			e.preventDefault();
			selection.start();
			selection.click(book.id);
			return;
		}
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !el) return;
		e.preventDefault();
		pullOff(el, {
			href: `${base}/book/${book.id}`,
			cover: book.cover_url ? book.cover_url.replace(/\/sm(?=\?|$)/, '/md') : null,
			title: book.title,
			author,
			bg,
			fg,
			band: fg
		});
	}
	const label = $derived(
		`${book.title}${book.authors.length ? ` by ${book.authors.join(', ')}` : ''}${
			book.read_status === 'finished' ? ', read' : book.read_status === 'in_progress' ? (typeof book.progress === 'number' ? `, reading, ${Math.round(book.progress)}%` : ', reading') : ''
		}${book.mine === false ? ', not in your library' : ''}`
	);
</script>

<svelte:element
	this={selecting ? 'button' : 'a'}
	bind:this={el}
	type={selecting ? 'button' : undefined}
	role={selecting ? 'button' : 'link'}
	href={selecting ? undefined : `${base}/book/${book.id}`}
	aria-pressed={selecting ? picked : undefined}
	onclick={selecting ? (e: MouseEvent) => selection.click(book.id, e) : open}
	title={label}
	aria-label={selecting ? `Select ${label}` : label}
	class="spine group relative flex shrink-0 flex-col items-center justify-between rounded-t-[3px] py-3 transition-transform duration-150 hover:-translate-y-2 focus-visible:-translate-y-2 {picked ? '-translate-y-2' : ''} {shaded
		? 'opacity-40 hover:opacity-100 focus-visible:opacity-100'
		: ''}"
	class:lit
	class:picked
	class:art
	style="width:{look.width}px;height:{look.height}px;--spine-bg:{bg};background-color:{bg};color:{fg}{art
		? `;--art:url(${art.src});--halo:${art.halo}`
		: ''}"
	data-sveltekit-preload-data={selecting ? undefined : 'hover'}
>
	<span class="h-0.5 w-[70%] bg-current opacity-50 {artStyle ? 'invisible' : ''}" aria-hidden="true"></span>
	<span
		class="max-h-[64%] overflow-hidden font-serif leading-none whitespace-nowrap [writing-mode:vertical-rl]"
		class:rotate-180={!upright}
		style="font-size:{Math.round(16 * scale)}px"
		aria-hidden="true"
		>{#each titleParts as part, i (i)}{#if part.hit}<mark class="rounded-[2px] bg-accent text-accent-fg">{part.text}</mark>{:else}{part.text}{/if}{/each}</span
	>
	<span
		class="max-h-[26%] overflow-hidden text-[0.55rem] tracking-[0.1em] whitespace-nowrap uppercase opacity-75 [writing-mode:vertical-rl]"
		class:rotate-180={!upright}
		aria-hidden="true"
		>{author}</span
	>
	{#if book.read_status === 'finished'}
		<span
			class="absolute -top-1 right-1 h-6 w-2.5 bg-accent [clip-path:polygon(0_0,100%_0,100%_100%,50%_78%,0_100%)]"
			aria-hidden="true"
		></span>
	{:else if book.read_status === 'in_progress'}
		<ReadingStrip progress={book.progress} decorative class="rounded-t-[3px]" />
	{/if}
	{#if selecting}<SelectMark on={picked} size="sm" />{/if}
</svelte:element>

<style>
	.spine {
		box-shadow:
			inset -6px 0 0 rgb(0 0 0 / 0.18),
			inset 2px 0 0 rgb(255 255 255 / 0.08),
			0 0 0 1px var(--color-edge);
		transition-property: transform, opacity;
	}
	/* Artwork from the cover, with the same rounded-cloth light; lettering gets a soft halo. */
	.art {
		background-image:
			linear-gradient(90deg, rgb(0 0 0 / 0.28), transparent 16%, rgb(255 255 255 / 0.1) 44%, transparent 62%, rgb(0 0 0 / 0.24)),
			var(--art);
		background-size: 100% 100%;
		text-shadow: 0 0 6px var(--halo), 0 0 2px var(--halo);
	}
	.art > span:nth-child(2) {
		font-weight: 560;
		font-family: var(--font-brand);
	}
	/* A pool of lamplight around a matching book. */
	.lit {
		box-shadow:
			inset -6px 0 0 rgb(0 0 0 / 0.18),
			inset 2px 0 0 rgb(255 255 255 / 0.08),
			0 0 0 2px var(--cwa-lamp),
			0 -6px 28px 4px color-mix(in srgb, var(--cwa-lamp) 50%, transparent);
	}
	/* A selected book: a brass outline, lifted off the plank. */
	.picked {
		box-shadow:
			inset -6px 0 0 rgb(0 0 0 / 0.18),
			0 0 0 2px var(--color-bg),
			0 0 0 4px var(--color-accent);
	}
</style>
