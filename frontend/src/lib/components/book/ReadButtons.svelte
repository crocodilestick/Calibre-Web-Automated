<script lang="ts">
	import { base } from '$app/paths';
	import { AUDIO, readHref, type BookDetail, type ReadStatus } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import SendToEreader from '$lib/components/book/SendToEreader.svelte';
	import { formatBytes } from '$lib/format';
	import { session } from '$lib/state/session.svelte';

	let {
		book,
		readable,
		canRead,
		canDownload,
		readStatus,
		row = false
	}: { book: BookDetail; readable: BookDetail['formats']; canRead: boolean; canDownload: boolean; readStatus: ReadStatus; row?: boolean } =
		$props();

	const canSend = $derived(session.loggedIn && session.can('download') && book.formats.length > 0);
	let sendOpen = $state(false);
	let sendBox = $state<HTMLElement>();

	// Close the send panel on Escape or a click outside it.
	$effect(() => {
		if (!sendOpen) return;
		const onKey = (e: KeyboardEvent) => e.key === 'Escape' && (sendOpen = false);
		const onClick = (e: MouseEvent) => sendBox && !sendBox.contains(e.target as Node) && (sendOpen = false);
		window.addEventListener('keydown', onKey);
		window.addEventListener('click', onClick, true);
		return () => {
			window.removeEventListener('keydown', onKey);
			window.removeEventListener('click', onClick, true);
		};
	});
</script>

<div class={row ? 'flex flex-wrap items-center gap-2.5' : 'flex flex-col gap-2'}>
	{#if canRead}
		<a class="btn-primary {row ? 'min-h-11 px-6' : 'min-h-12 w-full text-base'}" href={readHref(book.id, readable[0], base)}>
			<Icon name="book_open" size={17} />{#if AUDIO.has(readable[0].format.toUpperCase())}{readStatus === 'in_progress' ? 'Keep listening' : 'Listen'}{:else}{readStatus === 'in_progress' ? 'Keep reading' : 'Read##the button that opens the book'}{/if}{readable.length > 1 ? ` ${readable[0].format}` : ''}
		</a>
	{/if}
	{#if canDownload}
		{#each book.formats as f (f.format)}
			<a class="btn-brass {row ? 'min-h-11 px-4' : 'min-h-12 w-full justify-between'}" href={f.download_url} download>
				<span class="flex items-center gap-2"><Icon name="download" size={16} />Download {f.format}</span>
				<span class="text-xs text-subtle">{formatBytes(f.size_bytes)}</span>
			</a>
		{/each}
	{/if}
	{#if canSend}
		<div class={row ? 'relative' : 'flex flex-col'} bind:this={sendBox}>
			<button type="button" class="btn-brass {row ? 'min-h-11 px-4' : 'w-full justify-start'}" aria-expanded={sendOpen} onclick={() => (sendOpen = !sendOpen)}>
				<Icon name="monitor" size={16} />Send to eReader
			</button>
			{#if sendOpen}
				<div
					class="rounded-xl border border-line bg-surface p-4 shadow-card {row ? 'absolute top-full left-0 z-30 mt-2 w-80' : 'mt-2 min-w-0'}"
					role="dialog"
					aria-label="Send to eReader"
				>
					<SendToEreader {book} autoload />
				</div>
			{/if}
		</div>
	{/if}
</div>
{#if canRead && readable.length > 1}
	<p class="mt-3 text-xs text-subtle {row ? '' : 'text-center'}">
		Also opens as
		{#each readable.slice(1) as f, i (f.format)}{i ? ', ' : ''}<a
				class="text-accent hover:underline"
				href={readHref(book.id, f, base)}>{f.format}</a
			>{/each}
	</p>
{/if}
