<script lang="ts">
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';

	let { children } = $props();
</script>

<SubTabs tabs={[
	{ href: '/admin/metadata', label: 'Settings' },
	{ href: '/admin/metadata/repair', label: 'Repair' }
]} />

{@render children()}
