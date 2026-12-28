<script lang="ts">
	// The brass check disc on a selected spine or cover.
	let { on, size = 'md' }: { on: boolean; size?: 'sm' | 'md' } = $props();
</script>

<span
	class="pointer-events-none absolute left-1/2 z-10 grid -translate-x-1/2 place-items-center rounded-full border-2 transition-colors {size === 'sm'
		? 'bottom-2 size-5'
		: 'top-2 size-7'} {on ? 'border-accent bg-accent text-accent-fg' : 'border-fg/70 bg-black/45 text-transparent'}"
	aria-hidden="true"
>
	<svg width={size === 'sm' ? 11 : 14} height={size === 'sm' ? 11 : 14} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
</span>
