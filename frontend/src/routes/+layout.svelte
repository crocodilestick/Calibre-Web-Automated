<script lang="ts">
	import '../app.css';
	import { afterNavigate } from '$app/navigation';
	import { markOpened } from '$lib/home';

	afterNavigate(() => markOpened());

	let { children } = $props();
</script>

{@render children()}
