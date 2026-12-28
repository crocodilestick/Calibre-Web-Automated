<script lang="ts">
	import type { ConfigForm } from '$lib/config-form.svelte';
	import Notice from '../Notice.svelte';

	// What the server said about the last save, above the tab's sections.
	let { form }: { form: ConfigForm } = $props();
</script>

{#if form.restarting}<Notice kind="info">Saved. CWA is restarting to apply it and will be back in a few seconds.</Notice>{/if}
{#each form.warnings as w (w)}<Notice kind="info">{w}</Notice>{/each}
