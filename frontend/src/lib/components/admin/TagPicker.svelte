<script lang="ts">
	// The tags of a restriction, suggested from the library as in the magic shelf rules. A tag no
	// book has yet can be typed too; a comma separates several.
	import ValueMany from '$lib/components/shelves/ValueMany.svelte';

	let { label, values = $bindable() }: { label: string; values: string[] } = $props();

	function set(tags: string[]) {
		const all = tags.flatMap((t) => t.split(',')).map((t) => t.trim()).filter(Boolean);
		values = all.filter((t, i) => all.findIndex((other) => other.toLowerCase() === t.toLowerCase()) === i);
	}
</script>

<ValueMany field="tag" label="Tag" name={label} free {values} onchange={set} />
