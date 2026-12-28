<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import KoboSyncGuide from './KoboSyncGuide.svelte';

	let open = $state(false);
</script>

<button
	type="button"
	class="inline-flex items-center gap-1 rounded-full border border-line bg-surface-2 px-2 py-0.5 text-xs whitespace-nowrap text-muted hover:border-accent hover:text-accent"
	aria-haspopup="dialog"
	title="How Kobo sync works"
	onclick={() => (open = true)}
>
	<Icon name="download" size={12} class="shrink-0" />Syncs to Kobo
	<span aria-hidden="true" class="font-semibold">?</span>
</button>
<KoboSyncGuide bind:open />
