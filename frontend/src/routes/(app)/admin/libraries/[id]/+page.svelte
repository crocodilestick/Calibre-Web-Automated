<script lang="ts">
	import SharedLibraryForm from '$lib/components/admin/SharedLibraryForm.svelte';

	let { data } = $props();
</script>

<svelte:head><title>{data.library.name} · Admin</title></svelte:head>

{#key data.library.id}
	<SharedLibraryForm library={data.library} people={data.people} originals={data.originals} />
{/key}
