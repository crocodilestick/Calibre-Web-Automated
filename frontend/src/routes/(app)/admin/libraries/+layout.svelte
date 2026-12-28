<script lang="ts">
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';

	let { children } = $props();
</script>

<SubTabs tabs={[
	{ href: '/admin/libraries', label: 'Your libraries', also: '/admin/libraries/new' },
	{ href: '/admin/libraries/folders', label: 'Folders and files' },
	{ href: '/admin/libraries/merge', label: 'Another Calibre library' }
]} />

{@render children()}
