<script lang="ts">
	import { base } from '$app/paths';
	import HardcoverMatches from '$lib/components/admin/review/HardcoverMatches.svelte';

	let { data } = $props();
</script>

<svelte:head><title>Hardcover matches · Review · Admin</title></svelte:head>

<HardcoverMatches list={data.list} />

<p class="text-sm text-muted">
	Start a lookup, set its schedule or undo a match it applied by itself in <a class="text-accent hover:underline" href="{base}/admin/hardcover">Settings › Hardcover</a>.
</p>
