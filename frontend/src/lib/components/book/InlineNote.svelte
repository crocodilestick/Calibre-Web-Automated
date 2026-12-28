<script lang="ts">
	import type { Task } from '$lib/task.svelte';
	import Icon from '$lib/components/Icon.svelte';

	let { task }: { task: Task } = $props();
</script>

{#if task.error}
	<p role="alert" class="mt-2 flex items-start gap-1.5 text-xs text-danger"><Icon name="alert" size={13} class="mt-px shrink-0" />{task.error}</p>
{:else if task.done}
	<p role="status" class="mt-2 flex items-start gap-1.5 text-xs text-success"><Icon name="check" size={13} class="mt-px shrink-0" />{task.done}</p>
{/if}
