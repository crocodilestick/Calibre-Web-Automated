<script lang="ts">
	import { heat } from '$lib/stats/palette';
	import { clockHour } from '$lib/stats/shape';

	let { hours }: { hours: number[] } = $props();
	const m = $derived(Math.max(1, ...hours));
</script>

<div class="strip" role="img" aria-label="Events by hour of day; busiest at {clockHour(hours.indexOf(Math.max(...hours)))}">
	{#each hours as v, h (h)}<i style:background={heat(Math.max(0.02, v / m))} data-tip="{clockHour(h)}\n{v} events"></i>{/each}
</div>
<div class="st-axis"><span>midnight</span><span>6</span><span>noon</span><span>18</span><span>23</span></div>

<style>
	.strip {
		display: grid;
		grid-template-columns: repeat(24, minmax(0, 1fr));
		gap: 2px;
	}
	.strip i {
		height: 26px;
		border-radius: 3px;
	}
</style>
