<script lang="ts">
	// Palette (saved to the user's profile, so it follows them to every device) and
	// night/daylight (this device only, same as the top bar's switch).
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { choosePalette } from '$lib/state/palette-choice';
	import { PALETTES, theme, type Palette } from '$lib/state/theme.svelte';

	// A few spines on each swatch so the choice is judged against books, not a flat colour.
	const SPINES = [
		['#7a2e2a', 70],
		['#2f4f6b', 86],
		['#5b4a1f', 62],
		['#2a5a5a', 80],
		['#6b3f5e', 74]
	] as const;

	let error = $state('');
	let busy = $state(false);

	async function pick(palette: Palette) {
		busy = true;
		error = (await choosePalette(palette)) ?? '';
		busy = false;
	}
</script>

<Section title="Appearance" description="The colour of your reading room, by night and by day. Brass and the shelves stay the same.">
	{#if error}<Notice kind="error">{error}</Notice>{/if}

	<div role="radiogroup" aria-label="Night palette" class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
		{#each PALETTES as p (p.key)}
			{@const on = theme.palette === p.key}
			{@const day = theme.choice === 'light'}
			{@const c = day ? p.day : p}
			<button
				type="button"
				role="radio"
				aria-checked={on}
				class="swatch group rounded-card border-2 p-0 text-left transition-colors {on ? 'border-accent' : 'border-transparent hover:border-line'}"
				disabled={busy}
				onclick={() => pick(p.key)}
			>
				<span class="block overflow-hidden rounded-[calc(var(--radius-card)-2px)]" style="background:{c.bg}">
					<span class="flex h-24 items-end gap-[3px] px-3 pt-3">
						{#each SPINES as [c, h], i (i)}
							<span class="block w-3.5 rounded-t-[2px]" style="height:{h}%;background:{c}"></span>
						{/each}
					</span>
					<span class="block h-1.5 border-t-2" style="background:{day ? '#8a6440' : (p.wood ?? '#3a2a1c')};border-color:{day ? '#a87f57' : (p.lip ?? '#5a4129')}"></span>
					<span class="flex items-center justify-between px-3 py-2" style="background:{c.surface};border-top:1px solid {c.line}">
						<span class="text-sm {day ? 'text-[#13241f]' : 'text-[#ede4cf]'}">{p.label}</span>
						{#if on}<span class="h-2 w-2 rounded-full {day ? 'bg-[#8a5f12]' : 'bg-[#e0b04a]'}" aria-hidden="true"></span>{/if}
					</span>
				</span>
			</button>
		{/each}
	</div>

	<div class="mt-4 flex flex-wrap items-center gap-3 text-sm">
		<span class="text-muted">On this device</span>
		<div class="inline-flex rounded-card border border-line p-0.5" role="radiogroup" aria-label="Night or daylight">
			<button type="button" role="radio" aria-checked={theme.choice === 'dark'}
				class="rounded-[calc(var(--radius-card)-2px)] px-3 py-1 {theme.choice === 'dark' ? 'bg-accent text-accent-fg' : 'text-muted hover:text-fg'}"
				onclick={() => theme.set('dark')}>Night</button>
			<button type="button" role="radio" aria-checked={theme.choice === 'light'}
				class="rounded-[calc(var(--radius-card)-2px)] px-3 py-1 {theme.choice === 'light' ? 'bg-accent text-accent-fg' : 'text-muted hover:text-fg'}"
				onclick={() => theme.set('light')}>Daylight</button>
		</div>
	</div>
</Section>
