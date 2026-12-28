<script lang="ts">
	import { page } from '$app/state';
	import AdminNav from '$lib/components/admin/AdminNav.svelte';

	let { children } = $props();
	// The stats page is a dashboard of charts; give it the room the other pages don't need.
	const wide = $derived(page.url.pathname.endsWith('/admin/stats'));
</script>

<div class="mx-auto {wide ? 'max-w-7xl' : 'max-w-5xl'}">
	<p class="mb-1 text-xs font-semibold tracking-[0.2em] text-subtle uppercase">Settings</p>
	<AdminNav />
	{@render children()}
</div>
