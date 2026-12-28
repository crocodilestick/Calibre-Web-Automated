<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon, { type IconName } from '$lib/components/Icon.svelte';

	let { title, icon, ontoggle, children }: { title: string; icon: IconName; ontoggle?: (open: boolean) => void; children: Snippet } =
		$props();
</script>

<details class="group mt-2 rounded-md border border-line bg-surface/40" ontoggle={(e) => ontoggle?.((e.currentTarget as HTMLDetailsElement).open)}>
	<summary class="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 text-sm font-medium select-none hover:text-accent [&::-webkit-details-marker]:hidden">
		<Icon name={icon} size={15} />
		<span class="flex-1">{title}</span>
		<Icon name="chevron_down" size={15} class="text-subtle transition-transform group-open:rotate-180" />
	</summary>
	<div class="px-3 pt-1 pb-3">{@render children()}</div>
</details>
