<script lang="ts">
	import { bookMotion, bookView, spineStyle, spineWidth, type BookView } from '$lib/state/view.svelte';
	import type { SpineStyle } from '$lib/spine-art';

	// How cover spines are drawn.
	const STYLES: { value: SpineStyle; label: string; hint: string }[] = [
		{ value: 'soft', label: 'Soft', hint: 'Sharp head, soft-focus body' },
		{ value: 'tritone', label: 'Tritone', hint: "Recoloured in the cover's own three tones" },
		{ value: 'mix', label: 'Mix', hint: 'Tritone for busy or grey covers, soft for the rest' },
		{ value: 'blend', label: 'Blend', hint: 'Each spine its own mix of soft and tritone' }
	];

	const OPTIONS: { value: BookView; label: string; path: string }[] = [
		{ value: 'stack', label: 'Shelf view', path: 'M5 3v14M10 3v14M15 5l4 12M3 21h18' },
		{ value: 'cloth', label: 'Shelf view in cover colours', path: 'M4 4h4v13H4zM10 6h4v11h-4zM16 5l3 12M3 21h18M4 7h4M10 9h4' },
		{ value: 'covers', label: 'Cover view', path: 'M4 4h6v8H4zM14 4h6v8h-6zM3 17h18M3 21h18' }
	];
</script>

<div class="inline-flex flex-wrap items-center justify-end gap-2">
{#if bookView.mode === 'cloth'}
	<div class="inline-flex overflow-hidden rounded-full border border-accent/55 text-xs" role="group" aria-label="Spine style">
		{#each STYLES as s (s.value)}
			<button
				type="button"
				class="h-9 px-3 text-muted transition-colors hover:text-fg aria-pressed:bg-accent-soft aria-pressed:text-fg"
				aria-pressed={spineStyle.value === s.value}
				title={s.hint}
				onclick={() => spineStyle.set(s.value)}>{s.label}</button
			>
		{/each}
	</div>
{/if}
{#if bookView.mode !== 'covers'}
<button
	type="button"
	class="grid h-9 w-11 place-items-center rounded-full border border-line text-muted transition-colors hover:text-fg aria-pressed:bg-surface-3 aria-pressed:text-accent"
	aria-pressed={spineWidth.value === 'pages'}
	aria-label="Spine width by page count"
	title={spineWidth.value === 'pages' ? 'Spine width: by page count (books Calibre has counted)' : 'Spine width: varied'}
	onclick={() => spineWidth.set(spineWidth.value === 'pages' ? 'varied' : 'pages')}
>
	<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><path d="M4 5v14M8 5v14M14 5h6v14h-6zM14 9h6M14 13h6" />{#if spineWidth.value !== 'pages'}<path d="M2 4l20 16" />{/if}</svg
	>
</button>
{/if}
<button
	type="button"
	class="grid h-9 w-11 place-items-center rounded-full border border-line text-muted transition-colors hover:text-fg aria-pressed:bg-surface-3 aria-pressed:text-accent"
	aria-pressed={bookMotion.on}
	aria-label="Book opening animation"
	title={bookMotion.on ? 'Book opening animation: on' : 'Book opening animation: off'}
	onclick={() => bookMotion.set(!bookMotion.on)}
>
	<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
		><path d="M9 6h8v14H9zM9 6l3-3h8v14l-3 3" />{#if bookMotion.on}<path d="M3 9h3M2 13h4M3 17h3" />{:else}<path d="M2 4l20 16" />{/if}</svg
	>
</button>
<div class="inline-flex overflow-hidden rounded-full border border-line" role="group" aria-label="Show books as">
	{#each OPTIONS as option (option.value)}
		<button
			type="button"
			class="grid h-9 w-11 place-items-center text-muted transition-colors hover:text-fg aria-pressed:bg-surface-3 aria-pressed:text-accent"
			aria-pressed={bookView.mode === option.value}
			aria-label={option.label}
			title={option.label}
			onclick={() => bookView.set(option.value)}
		>
			<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d={option.path} /></svg>
		</button>
	{/each}
</div>
</div>
