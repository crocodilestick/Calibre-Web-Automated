<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import { shelfIcon } from '$lib/shelf-icon';
	import LineIcon from '$lib/shelf-icons/LineIcon.svelte';

	let { icon, size = 20, class: className = '' }: { icon: string | null; size?: number; class?: string } =
		$props();
	const shown = $derived(shelfIcon(icon));
</script>

{#if shown.kind === 'emoji'}
	<span class="leading-none {className}" style="font-size:{size}px" aria-hidden="true">{shown.text}</span>
{:else if shown.kind === 'line'}
	<LineIcon icon={shown.icon} tint={shown.tint} {size} class={className} />
{:else}
	<Icon name={shown.name} {size} class={className} />
{/if}
