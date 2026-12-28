<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';

	// Small screenshots that open large on a click or tap. A mouse resting on one shows it bigger at once.
	let { label, pictures }: { label: string; pictures: { src: string; caption: string }[] } = $props();

	let dialog = $state<HTMLDialogElement>();
	let shown = $state(0);

	function open(i: number) {
		shown = i;
		dialog?.showModal();
	}
	const step = (by: number) => (shown = (shown + by + pictures.length) % pictures.length);
	function onkeydown(e: KeyboardEvent) {
		if (e.key === 'ArrowRight') step(1);
		else if (e.key === 'ArrowLeft') step(-1);
	}
</script>

<ul class="flex shrink-0 gap-2">
	{#each pictures as picture, i (picture.caption)}
		<li class="group relative">
			<button
				type="button"
				class="block overflow-hidden rounded border border-line hover:border-accent"
				onclick={() => open(i)}
			>
				<img src={picture.src} alt={picture.caption} width="720" height="957" class="aspect-3/4 h-auto w-20 object-cover" />
			</button>
			<img
				src={picture.src}
				alt=""
				width="720"
				height="957"
				class="pointer-events-none absolute top-1/2 right-full z-20 mr-3 hidden h-auto w-72 max-w-none -translate-y-1/2 rounded border border-line shadow-card md:pointer-fine:group-hover:block"
			/>
		</li>
	{/each}
</ul>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions (Escape closes it too) -->
<dialog
	bind:this={dialog}
	aria-label={label}
	{onkeydown}
	onclick={(e) => e.target === dialog && dialog?.close()}
	class="m-auto max-h-none w-fit max-w-[calc(100vw-1.5rem)] rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/70"
>
	<div class="flex flex-col gap-3 p-3">
		<div class="flex items-center justify-between gap-3">
			<h3 class="font-serif text-lg">{label}</h3>
			<button type="button" class="btn-ghost px-2" aria-label="Close" onclick={() => dialog?.close()}>
				<Icon name="x" size={18} />
			</button>
		</div>
		<img
			src={pictures[shown].src}
			alt={pictures[shown].caption}
			width="720"
			height="957"
			class="mx-auto h-auto max-h-[calc(100dvh-11rem)] w-auto max-w-full rounded border border-line"
		/>
		<div class="flex items-center justify-between gap-3">
			<button type="button" class="btn-ghost px-2" aria-label="Previous picture" onclick={() => step(-1)}>
				<Icon name="chevron_left" size={18} />
			</button>
			<!-- w-0 grow: the caption wraps to the picture's width instead of widening the dialog -->
			<p class="w-0 grow text-center text-sm text-muted" aria-live="polite">{pictures[shown].caption}</p>
			<button type="button" class="btn-ghost px-2" aria-label="Next picture" onclick={() => step(1)}>
				<Icon name="chevron_right" size={18} />
			</button>
		</div>
	</div>
</dialog>
