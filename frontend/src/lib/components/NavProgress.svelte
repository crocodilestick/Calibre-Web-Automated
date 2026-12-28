<script lang="ts">
	import { navigating } from '$app/state';

	// A thin brass bar along the top edge while SvelteKit loads the next page.
	// Shown after a short delay so instant (cached) navigations don't flash it.
	let visible = $state(false);
	let done = $state(false);

	$effect(() => {
		if (navigating.to) {
			done = false;
			const timer = setTimeout(() => (visible = true), 120);
			return () => clearTimeout(timer);
		}
		if (visible) {
			done = true;
			const timer = setTimeout(() => {
				visible = false;
				done = false;
			}, 250);
			return () => clearTimeout(timer);
		}
	});
</script>

{#if visible}
	<div class="pointer-events-none fixed inset-x-0 top-0 z-[60] h-[3px]" role="progressbar" aria-label="Loading page" aria-busy={!done}>
		<div class="nav-bar h-full bg-accent shadow-[0_0_8px_var(--color-accent)]" class:done></div>
	</div>
{/if}

<style>
	.nav-bar {
		width: 85%;
		transform-origin: left;
		animation: nav-grow 8s cubic-bezier(0.1, 0.7, 0.2, 1) forwards;
	}
	.nav-bar.done {
		width: 100%;
		animation: none;
		opacity: 0;
		transition:
			width 150ms ease-out,
			opacity 200ms 100ms ease-out;
	}
	@keyframes nav-grow {
		from {
			transform: scaleX(0);
		}
		to {
			transform: scaleX(1);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.nav-bar {
			animation: none;
			opacity: 0.8;
		}
	}
</style>
