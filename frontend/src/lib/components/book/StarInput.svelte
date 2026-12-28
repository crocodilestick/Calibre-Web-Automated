<script lang="ts">
	// Five stars to set. A tap gives a whole star; sliding along them gives halves, with the stars
	// larger under the finger. A mouse picks halves directly. Keyboards and screen readers get
	// the range input underneath.
	import { dateLocale } from '$lib/i18n';
	import Icon from '$lib/components/Icon.svelte';

	let {
		rating,
		busy = false,
		label,
		describe = (value) => (value === 0 ? 'Not rated' : value === 2 ? '1 star' : `${number(value)} stars`),
		clears = false,
		onrate
	}: {
		rating: number | null;
		busy?: boolean;
		/** What the stars are for, and what 0-10 means, for screen readers. */
		label: string;
		describe?: (value: number) => string;
		/** Picking the current rating again takes it off. */
		clears?: boolean;
		/** Gets 1-10, or null to take the rating off; the stars show it while it is saved. */
		onrate: (rating: number | null) => unknown;
	} = $props();

	const GROWN = 1.4;
	const HOLD = 180; // ms until a resting finger enlarges the stars
	const SLOP = 6; // px a tap may wander

	let row = $state<HTMLElement>();
	/** What is shown instead of the rating: under the pointer, or being saved. */
	let shown = $state<number | null>(null);
	/** Where the enlarged stars stand on the screen. */
	let grown = $state<{ left: number; width: number; shift: number } | null>(null);
	let press: { x: number; sliding: boolean } | null = null;
	let hold: ReturnType<typeof setTimeout> | undefined;
	let settle: ReturnType<typeof setTimeout> | undefined;

	const value = $derived(shown ?? rating ?? 0);
	const number = (value: number) => (value / 2).toLocaleString(dateLocale);

	function at(x: number, half: boolean) {
		const { left, width } = grown ?? row!.getBoundingClientRect();
		const place = Math.min(Math.max((x - left) / width, 0.001), 1);
		return half ? Math.ceil(place * 10) : Math.ceil(place * 5) * 2;
	}

	/** Larger around the finger, which stays on its star, and inside the screen. */
	function grow(x: number) {
		if (grown || !row) return;
		const { left, width } = row.getBoundingClientRect();
		const wide = width * GROWN;
		// A panel cuts off what stands out of it.
		const inside = (row.closest('dialog, aside') ?? document.documentElement).getBoundingClientRect();
		const to = Math.max(inside.left + 8, Math.min(x - (x - left) * GROWN, inside.right - 8 - wide));
		grown = { left: to, width: wide, shift: to - left };
	}

	function release() {
		clearTimeout(hold);
		press = grown = null;
	}

	async function save(next: number) {
		if (next === (rating ?? 0)) {
			shown = null;
			return;
		}
		shown = next;
		await onrate(next || null);
		shown = null;
	}

	function onpointerdown(e: PointerEvent) {
		if (busy || !e.isPrimary || e.button) return;
		press = { x: e.clientX, sliding: false };
		if (e.pointerType === 'mouse') return;
		row?.setPointerCapture(e.pointerId);
		const x = e.clientX;
		hold = setTimeout(() => {
			grow(x);
			shown = at(x, false);
		}, HOLD);
	}

	function onpointermove(e: PointerEvent) {
		if (busy || !e.isPrimary) return;
		if (e.pointerType === 'mouse') {
			shown = at(e.clientX, true);
			return;
		}
		if (!press) return;
		if (!press.sliding && Math.abs(e.clientX - press.x) <= SLOP) return;
		clearTimeout(hold);
		press.sliding = true;
		grow(press.x);
		shown = at(e.clientX, true);
	}

	function onpointerup(e: PointerEvent) {
		if (!press || !e.isPrimary) return;
		const next = at(e.clientX, press.sliding || e.pointerType === 'mouse');
		const again = clears && !press.sliding && next === rating;
		release();
		void save(again ? 0 : next);
	}

	/** The page scrolls instead, or the pointer left. */
	function cancel() {
		release();
		if (!busy) shown = null;
	}

	/** Keys: saved once they rest, so walking from 1 to 5 is one change. */
	function oninput(e: Event) {
		shown = Number((e.currentTarget as HTMLInputElement).value);
		clearTimeout(settle);
		const later = () => {
			if (busy) settle = setTimeout(later, 200);
			else if (shown !== null) void save(shown);
		};
		settle = setTimeout(later, 700);
	}

	$effect(() => () => {
		clearTimeout(hold);
		clearTimeout(settle);
	});
</script>

<!-- The range input inside does the same for keyboards and screen readers. -->
<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	bind:this={row}
	class="relative h-11 w-[11.25rem] shrink-0 cursor-pointer touch-pan-y rounded-lg text-accent select-none [-webkit-touch-callout:none] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-accent"
	class:z-20={grown}
	data-star-input
	data-grown={grown ? '' : undefined}
	{onpointerdown}
	{onpointermove}
	{onpointerup}
	onpointercancel={cancel}
	onpointerleave={(e) => e.pointerType === 'mouse' && cancel()}
>
	<div
		class="flex h-full origin-left items-center transition-transform duration-150 motion-reduce:transition-none"
		style:transform={grown ? `translateX(${grown.shift}px) scale(${GROWN})` : undefined}
	>
		{#each [1, 2, 3, 4, 5] as n (n)}
			<span class="relative grid h-full flex-1 place-items-center">
				<Icon name="star" size={26} class={value >= n * 2 ? '' : 'text-subtle/60'} filled={value >= n * 2} />
				{#if value === n * 2 - 1}
					<span class="absolute inset-0 grid place-items-center [clip-path:inset(0_50%_0_0)]"><Icon name="star" size={26} filled /></span>
				{/if}
			</span>
		{/each}
	</div>
	{#if grown}
		<span
			class="pointer-events-none absolute -top-9 rounded-full border border-line bg-surface-3 px-3 py-1 text-sm font-medium text-fg tabular-nums shadow-card"
			style:left="{grown.shift + (grown.width * value) / 10}px"
			style:transform="translateX(-50%)"
			aria-hidden="true">{number(value)}</span
		>
	{/if}
	<input
		type="range"
		class="pointer-events-none absolute inset-0 h-full w-full opacity-0"
		min="0"
		max="10"
		step="1"
		{value}
		{oninput}
		aria-label={label}
		aria-valuetext={describe(value)}
	/>
</div>
