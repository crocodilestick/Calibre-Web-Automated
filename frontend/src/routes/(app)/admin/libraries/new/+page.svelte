<script lang="ts">
	import SharedLibraryForm from '$lib/components/admin/SharedLibraryForm.svelte';

	let { data } = $props();
</script>

<svelte:head><title>New library · Admin</title></svelte:head>

<SharedLibraryForm people={data.people} originals={data.originals} />
