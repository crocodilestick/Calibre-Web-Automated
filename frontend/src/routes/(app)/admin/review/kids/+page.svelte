<script lang="ts">
	import Section from '$lib/components/admin/Section.svelte';
	import KidsWaiting from '$lib/components/KidsWaiting.svelte';
</script>

<svelte:head><title>Kids · Review · Admin</title></svelte:head>

<Section title="Waiting for a grown-up" description="The kids see these books only after you say yes. The inbox in the top bar shows the same list">
	<KidsWaiting />
</Section>
