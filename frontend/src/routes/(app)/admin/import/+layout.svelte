<script lang="ts">
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';

	let { children } = $props();
</script>

<SubTabs tabs={[
	{ href: '/admin/import', label: 'New books' },
	{ href: '/admin/import/conversion', label: 'Conversion' },
	{ href: '/admin/import/backups', label: 'Backups' }
]} />

{@render children()}
