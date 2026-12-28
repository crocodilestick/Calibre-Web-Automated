<script lang="ts">
	// DjVu: the djvu-html5 viewer in a frame (web.read_book), under the reader's own bar. The
	// frame tells its page and is told where to open. PDFs have their own reader (PdfReader).
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import type { ReaderBook } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { PlaceKeeper, placeNumber } from '$lib/reader/keeper.svelte';
	import { timeReading } from '$lib/reader/reading-time';

	let { book }: { book: ReaderBook } = $props();

	let frame = $state<HTMLIFrameElement>();
	let page = $state(0);
	let pages = $state(0);
	let fullscreen = $state(false);
	const keeper = untrack(() => new PlaceKeeper(book));

	/** What the viewer sends: {cwaViewer: 'ready' | 'page', page, pages}. */
	function onMessage(e: MessageEvent) {
		if (e.origin !== location.origin || e.source !== frame?.contentWindow || !e.data?.cwaViewer) return;
		pages = Number(e.data.pages) || 0;
		if (e.data.cwaViewer === 'ready') {
			const { place, fraction } = keeper.start();
			const at = placeNumber(place, 'page') ?? (fraction && pages ? Math.max(1, Math.round(fraction * pages)) : null);
			if (at) {
				frame.contentWindow?.postMessage({ cwaGoTo: Math.min(at, pages || at) }, location.origin);
				page = at;
				return;
			}
		}
		page = Number(e.data.page) || 1;
		if (e.data.cwaViewer === 'page') keeper.note(`page:${page}`, pages ? page / pages : 0);
	}

	function toggleFullscreen() {
		if (document.fullscreenElement) document.exitFullscreen?.();
		else document.documentElement.requestFullscreen?.().catch(() => {});
	}

	onMount(() => {
		const onVis = () => document.visibilityState === 'hidden' && keeper.flush();
		const onFs = () => (fullscreen = !!document.fullscreenElement);
		document.addEventListener('visibilitychange', onVis);
		document.addEventListener('fullscreenchange', onFs);
		window.addEventListener('pagehide', keeper.flush);
		return () => {
			keeper.flush();
			document.removeEventListener('visibilitychange', onVis);
			document.removeEventListener('fullscreenchange', onFs);
			window.removeEventListener('pagehide', keeper.flush);
		};
	});

	$effect(() => untrack(() => timeReading(book, () => keeper.fraction)));
</script>

<svelte:head><title>{book.title} · Reader</title></svelte:head>
<svelte:window onmessage={onMessage} />

<div class="frame fixed inset-0 grid grid-rows-[auto_minmax(0,1fr)] bg-bg text-fg">
	<header class="flex h-13 items-center gap-2 border-b border-line/60 px-2 sm:px-3">
		<a href="{base}/book/{book.book_id}" class="icon-btn" aria-label="Back to the book" title="Back to the book"><Icon name="chevron_left" size={20} /></a>
		<div class="min-w-0 flex-1 px-1 text-center">
			<div class="truncate font-serif text-[1.15rem] leading-tight italic">{book.title}</div>
			{#if book.authors.length}<div class="truncate text-[0.7rem] tracking-wide text-subtle">{book.authors.join(', ')}</div>{/if}
		</div>
		<span class="min-w-10 text-right text-xs text-muted tabular-nums" title={keeper.offline ? 'Saved in this browser; will sync when the server answers' : undefined}>
			{#if page && pages}{page} / {pages}{/if}{#if keeper.offline}<span class="ml-1 text-danger">·</span>{/if}
		</span>
		<button type="button" class="icon-btn max-sm:hidden" aria-label={fullscreen ? 'Leave full screen' : 'Full screen'} title={fullscreen ? 'Leave full screen' : 'Full screen'} onclick={toggleFullscreen}>
			<Icon name={fullscreen ? 'minimize' : 'maximize'} size={18} />
		</button>
	</header>
	<iframe bind:this={frame} src={book.file_url} title={book.title} class="h-full w-full border-0" allow="fullscreen"></iframe>
</div>

<style>
	.frame {
		padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
	}
	.icon-btn {
		display: inline-grid;
		place-items: center;
		width: 2.5rem;
		height: 2.5rem;
		flex: none;
		border-radius: 999px;
	}
	.icon-btn:hover {
		background: var(--cwa-surface-2);
		color: var(--cwa-accent);
	}
</style>
