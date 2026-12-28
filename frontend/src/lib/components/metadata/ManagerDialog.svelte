<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { fitVisibleScreen } from '$lib/visible-screen';

	// The window of the Metadata manager: heading, a part that scrolls, buttons that stay. On
	// phones it fills the visible screen, above the keyboard.
	let {
		open = $bindable(false),
		eyebrow,
		title,
		onopen,
		onsubmit,
		children,
		footer
	}: {
		open?: boolean;
		eyebrow: string;
		title: string;
		/** Runs before the window shows. */
		onopen?: () => void;
		onsubmit: () => void;
		children: Snippet;
		footer: Snippet;
	} = $props();

	const uid = $props.id();
	let dialog = $state<HTMLDialogElement>();

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			onopen?.();
			dialog.showModal();
		} else if (!open && dialog.open) dialog.close();
	});
	$effect(() => (open && dialog ? fitVisibleScreen(dialog) : undefined));
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	aria-labelledby={uid}
	class="m-0 w-full max-w-none flex-col overflow-hidden border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60 open:flex max-sm:top-[var(--visible-top,0px)] max-sm:bottom-auto max-sm:h-[var(--visible-height,100dvh)] max-sm:max-h-none max-sm:border-0 sm:m-auto sm:max-h-[90dvh] sm:w-[min(36rem,calc(100vw-2rem))] sm:rounded-card sm:border"
>
	<form
		class="flex min-h-0 flex-1 flex-col"
		onsubmit={(e) => {
			e.preventDefault();
			onsubmit();
		}}
	>
		<header class="flex items-start gap-3 px-5 pt-5 pb-3">
			<div class="min-w-0 flex-1">
				<p class="eyebrow">{eyebrow}</p>
				<h2 id={uid} class="line-clamp-3 font-serif text-2xl leading-tight [overflow-wrap:anywhere]">{title}</h2>
			</div>
			<button type="button" class="-mt-1 -mr-2 grid size-10 shrink-0 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-fg" aria-label="Close" onclick={() => (open = false)}>
				<Icon name="x" size={18} />
			</button>
		</header>
		<div class="thin-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 pb-5">{@render children()}</div>
		<footer class="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{@render footer()}</footer>
	</form>
</dialog>
