<script lang="ts">
	// The PDF reader's panel: page colours, zoom, layout, and what to do with the file.
	import Icon from '$lib/components/Icon.svelte';
	import type { PdfFit, PdfPage, PdfSettings } from '$lib/reader/pdf';
	import { THEMES, type ReaderTheme } from '$lib/reader/settings';
	import { isUprightSpine } from '$lib/spines';

	interface Props {
		settings: PdfSettings;
		scale: number;
		awake: boolean;
		canDownload: boolean;
		onchange: (next: PdfSettings) => void;
		onfit: (value: PdfFit) => void;
		onzoom: (by: 1 | -1) => void;
		onrotate: () => void;
		onawake: (on: boolean) => void;
		onsave: () => void;
		onprint: () => void;
	}
	let { settings, scale, awake, canDownload, onchange, onfit, onzoom, onrotate, onawake, onsave, onprint }: Props = $props();

	const colours: { key: PdfPage; label: string; bg: string; fg: string }[] = [
		{ key: 'original', label: 'Original', bg: '#ffffff', fg: '#111111' },
		...(Object.entries(THEMES) as [ReaderTheme, (typeof THEMES)[ReaderTheme]][]).map(([key, t]) => ({ key, label: t.label, bg: t.bg, fg: t.fg }))
	];
	const HEIGHTS = ['6rem', '5.6rem', '6.2rem', '5.2rem', '5.9rem'];
	const set = (part: Partial<PdfSettings>) => onchange({ ...settings, ...part });
</script>

<div class="flex flex-col gap-6">
	<section aria-labelledby="ps-page">
		<h3 id="ps-page" class="eyebrow mb-3">Page</h3>
		<div class="flex items-end gap-2.5 px-1" role="radiogroup" aria-labelledby="ps-page">
			{#each colours as c, i (c.key)}
				<button
					type="button"
					role="radio"
					aria-checked={settings.page === c.key}
					class="spine relative flex w-12 items-center justify-center rounded-t-[3px] rounded-b-[1px] shadow-[inset_-3px_0_0_rgb(0_0_0/0.18),inset_2px_0_0_rgb(255_255_255/0.06)] transition-transform hover:-translate-y-1 focus-visible:-translate-y-1"
					class:is-on={settings.page === c.key}
					style="height:{HEIGHTS[i]};background:{c.bg};color:{c.fg};outline-color:var(--cwa-accent)"
					onclick={() => set({ page: c.key })}
				>
					<span class="font-serif text-[1.05rem] [writing-mode:vertical-rl]" class:rotate-180={!isUprightSpine(c.label)}>{c.label}</span>
					{#if settings.page === c.key}<span class="absolute top-2 right-0 left-0 mx-auto h-1 w-7 rounded-full bg-accent" aria-hidden="true"></span>{/if}
				</button>
			{/each}
		</div>
		<div class="plank -mt-px"></div>
		<p class="mt-3 text-xs text-subtle">Original keeps the file's own colours. The others recolour pictures too.</p>
	</section>

	<section aria-labelledby="ps-zoom">
		<h3 id="ps-zoom" class="eyebrow mb-3">Zoom</h3>
		<div class="mb-2 flex items-center justify-between rounded-full border border-line">
			<button type="button" class="icon-btn" aria-label="Zoom out" onclick={() => onzoom(-1)}><Icon name="minus" size={18} /></button>
			<output class="text-sm tabular-nums">{Math.round(scale * 100)}%</output>
			<button type="button" class="icon-btn" aria-label="Zoom in" onclick={() => onzoom(1)}><Icon name="plus" size={18} /></button>
		</div>
		<div class="grid grid-cols-3 gap-2">
			{#each [['auto', 'Automatic'], ['page-width', 'Fit width'], ['page-fit', 'Whole page']] as const as [value, label] (value)}
				<button type="button" class="seg" aria-pressed={settings.fit === value} onclick={() => onfit(value)}>{label}</button>
			{/each}
		</div>
	</section>

	<section aria-labelledby="ps-layout">
		<h3 id="ps-layout" class="eyebrow mb-3">Layout</h3>
		<div class="grid grid-cols-2 gap-2">
			{#each [['paginated', 'Pages'], ['scrolled', 'Scroll']] as const as [value, label] (value)}
				<button type="button" class="seg" aria-pressed={settings.flow === value} onclick={() => settings.flow !== value && set({ flow: value })}>{label}</button>
			{/each}
			{#each [[false, 'One page'], [true, 'Two pages']] as const as [value, label] (value)}
				<button type="button" class="seg" aria-pressed={settings.spread === value} onclick={() => set({ spread: value })}>{label}</button>
			{/each}
		</div>
		<div class="mt-4 flex flex-col gap-3 text-sm">
			{#if settings.spread}
				<label class="flex items-center justify-between gap-3">Cover stands alone <input type="checkbox" class="switch" checked={settings.cover} onchange={() => set({ cover: !settings.cover })} /></label>
			{/if}
			{#if typeof navigator !== 'undefined' && 'wakeLock' in navigator}
				<label class="flex items-center justify-between gap-3">Keep screen awake <input type="checkbox" class="switch" checked={awake} onchange={() => onawake(!awake)} /></label>
			{/if}
		</div>
	</section>

	<section aria-labelledby="ps-file">
		<h3 id="ps-file" class="eyebrow mb-3">File</h3>
		<div class="grid gap-2 {canDownload ? 'grid-cols-3' : 'grid-cols-1'}">
			<button type="button" class="seg flex items-center justify-center gap-1.5" onclick={onrotate}><Icon name="rotate" size={15} /> Rotate</button>
			{#if canDownload}
				<button type="button" class="seg flex items-center justify-center gap-1.5" onclick={onprint}><Icon name="printer" size={15} /> Print</button>
				<button type="button" class="seg flex items-center justify-center gap-1.5" onclick={onsave}><Icon name="download" size={15} /> Save</button>
			{/if}
		</div>
	</section>
</div>
