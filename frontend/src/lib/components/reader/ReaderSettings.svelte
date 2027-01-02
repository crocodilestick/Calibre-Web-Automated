<script lang="ts">
	// The reader's type and layout panel. Themes stand on a plank as spines.
	import { FONTS, LIMITS, THEMES, type ReaderFont, type ReaderSettings, type ReaderTheme } from '$lib/reader/settings';
	import { isUprightSpine } from '$lib/spines';

	let { settings = $bindable() }: { settings: ReaderSettings } = $props();

	const themes = Object.entries(THEMES) as [ReaderTheme, (typeof THEMES)[ReaderTheme]][];
	const fonts = Object.entries(FONTS) as [ReaderFont, (typeof FONTS)[ReaderFont]][];
	const FONT_CLASS: Record<ReaderFont, string> = {
		publisher: 'font-serif italic',
		literata: 'font-text',
		serif: 'font-[Georgia,serif]',
		sans: 'font-[system-ui,sans-serif]',
		songti: 'font-[Songti_SC,STSong,SimSun,serif]',
		heiti: 'font-[PingFang_SC,Heiti_SC,STHeiti,Microsoft_YaHei,sans-serif]',
		kaiti: 'font-[Kaiti_SC,STKaiti,KaiTi,serif]'
	};
	// Spine heights vary a little, like books on a real shelf.
	const HEIGHTS = ['5.6rem', '6.2rem', '5.2rem', '5.9rem'];

	const set = <K extends keyof ReaderSettings>(key: K, value: ReaderSettings[K]) => (settings = { ...settings, [key]: value });
	const num = (e: Event) => parseFloat((e.currentTarget as HTMLInputElement).value);
</script>

<div class="flex flex-col gap-6">
	<section aria-labelledby="rs-theme">
		<h3 id="rs-theme" class="eyebrow mb-3">Page</h3>
		<div class="flex items-end gap-2.5 px-1" role="radiogroup" aria-labelledby="rs-theme">
			{#each themes as [key, t], i (key)}
				<button
					type="button"
					role="radio"
					aria-checked={settings.theme === key}
					class="spine relative flex w-12 items-center justify-center rounded-t-[3px] rounded-b-[1px] shadow-[inset_-3px_0_0_rgb(0_0_0/0.18),inset_2px_0_0_rgb(255_255_255/0.06)] transition-transform hover:-translate-y-1 focus-visible:-translate-y-1"
					class:is-on={settings.theme === key}
					style="height:{HEIGHTS[i]};background:{t.bg};color:{t.fg};outline-color:var(--cwa-accent)"
					onclick={() => set('theme', key)}
				>
					<span class="font-serif text-[1.05rem] [writing-mode:vertical-rl]" class:rotate-180={!isUprightSpine(t.label)}>{t.label}</span>
					{#if settings.theme === key}
						<span class="absolute top-2 right-0 left-0 mx-auto h-1 w-7 rounded-full bg-accent" aria-hidden="true"></span>
					{/if}
				</button>
			{/each}
		</div>
		<div class="plank -mt-px"></div>
	</section>

	<section aria-labelledby="rs-font">
		<h3 id="rs-font" class="eyebrow mb-3">Typeface</h3>
		<div class="grid grid-cols-4 gap-2" role="radiogroup" aria-labelledby="rs-font">
			{#each fonts as [key, f] (key)}
				<button
					type="button"
					role="radio"
					aria-checked={settings.font === key}
					class="flex flex-col items-center gap-1 rounded-xl border px-1 py-2 transition-colors {settings.font === key
						? 'border-accent bg-accent-soft'
						: 'border-line hover:border-accent/60'}"
					onclick={() => set('font', key)}
				>
					<span class="text-2xl leading-none {FONT_CLASS[key]}">Aa</span>
					<span class="text-[0.7rem] text-muted">{f.label}</span>
				</button>
			{/each}
		</div>
	</section>

	<section class="flex flex-col gap-4" aria-label="Spacing">
		<label class="block">
			<span class="mb-1 flex justify-between text-sm"><span>Text size</span><output class="text-muted tabular-nums">{settings.fontSize}%</output></span>
			<input class="range" type="range" {...LIMITS.fontSize} value={settings.fontSize} oninput={(e) => set('fontSize', num(e))} />
		</label>
		<label class="block">
			<span class="mb-1 flex justify-between text-sm"
				><span>Line spacing</span><output class="text-muted tabular-nums">{settings.lineHeight.toFixed(1)}</output></span
			>
			<input class="range" type="range" {...LIMITS.lineHeight} value={settings.lineHeight} oninput={(e) => set('lineHeight', num(e))} />
		</label>
		<label class="block">
			<span class="mb-1 flex justify-between text-sm"><span>Margins</span><output class="text-muted tabular-nums">{settings.margin}</output></span>
			<input class="range" type="range" {...LIMITS.margin} value={settings.margin} oninput={(e) => set('margin', num(e))} />
		</label>
	</section>

	<section aria-labelledby="rs-layout">
		<h3 id="rs-layout" class="eyebrow mb-3">Layout</h3>
		<div class="grid grid-cols-2 gap-2">
			{#each [['paginated', 'Pages'], ['scrolled', 'Scroll']] as const as [value, label] (value)}
				<button type="button" class="seg" aria-pressed={settings.flow === value} onclick={() => set('flow', value)}>{label}</button>
			{/each}
			{#each [[1, 'One column'], [2, 'Two columns']] as const as [value, label] (value)}
				<button
					type="button"
					class="seg"
					aria-pressed={settings.columns === value}
					disabled={settings.flow === 'scrolled'}
					onclick={() => set('columns', value)}>{label}</button
				>
			{/each}
		</div>
		<div class="mt-4 flex flex-col gap-3 text-sm">
			<label class="flex items-center justify-between gap-3"
				>Justify text <input type="checkbox" class="switch" checked={settings.justify} onchange={() => set('justify', !settings.justify)} /></label
			>
			<label class="flex items-center justify-between gap-3"
				>Hyphenation <input type="checkbox" class="switch" checked={settings.hyphenate} onchange={() => set('hyphenate', !settings.hyphenate)} /></label
			>
			<label class="flex items-center justify-between gap-3"
				>Book's own styles <input type="checkbox" class="switch" checked={settings.bookStyles} onchange={() => set('bookStyles', !settings.bookStyles)} /></label
			>
			{#if typeof navigator !== 'undefined' && 'wakeLock' in navigator}
				<label class="flex items-center justify-between gap-3"
					>Keep screen awake <input type="checkbox" class="switch" checked={settings.keepAwake} onchange={() => set('keepAwake', !settings.keepAwake)} /></label
				>
			{/if}
		</div>
	</section>

</div>
