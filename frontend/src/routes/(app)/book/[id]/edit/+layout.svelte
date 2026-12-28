<script lang="ts">
	import { page } from '$app/state';

	let { children } = $props();
</script>

<!-- A fresh edit page per book: "Save & next" in the edit queue moves between books on
     this same route, and the page's form state is set up once per mount. -->
{#key page.params.id}
	{@render children()}
{/key}
