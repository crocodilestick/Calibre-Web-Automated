<script lang="ts">
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';

	let { children } = $props();
</script>

<SubTabs tabs={[
	{ href: '/admin/sign-in', label: 'Ways to sign in' },
	{ href: '/admin/sign-in/registration', label: 'Registration' },
	{ href: '/admin/sign-in/security', label: 'Security' }
]} />

{@render children()}
