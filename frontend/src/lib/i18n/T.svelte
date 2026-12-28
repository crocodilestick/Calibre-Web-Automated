<script lang="ts">
	// A sentence with elements inside it. Written by frontend/i18n/transform.mjs: `m` is the
	// text with <0>…</0> where element 0 goes, and snippet e0 draws that element.
	import type { Snippet } from 'svelte';
	import { __t, parts, pluralText, type Part } from './index';

	type Inner = { draw: Snippet<[Part[]]>; parts: Part[] };
	let { m, many, n, a = [], ...els }: { m: string; many?: string; n?: number; a?: unknown[]; [el: string]: unknown } = $props();
	const list = $derived(parts(many === undefined ? __t(m) : pluralText(m, many, n ?? 0), a));
</script>

{#snippet draw(items: Part[])}{#each items as p, i (i)}{#if typeof p === 'string'}{p}{:else if els[`e${p.i}`]}{@render (els[`e${p.i}`] as Snippet<[Inner]>)({ draw, parts: p.parts })}{:else}{@render draw(p.parts)}{/if}{/each}{/snippet}{@render draw(list)}
