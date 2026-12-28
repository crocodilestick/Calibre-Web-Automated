<script lang="ts">
	import Duplicates from '../../duplicates/+page.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

<Duplicates {data} />
