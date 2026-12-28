<script lang="ts">
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';

	let { children } = $props();
</script>

<SubTabs tabs={[
	{ href: '/admin/integrations', label: 'Downloads and requests' },
	{ href: '/admin/integrations/plugins', label: 'Calibre plugins' },
	{ href: '/admin/integrations/notifications', label: 'Notifications' }
]} />

{@render children()}
