<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { originals } from '$lib/i18n';
	import Icon from '$lib/components/Icon.svelte';
	import { wiki } from '$lib/state/wiki.svelte';

	// The small ? beside a setting. Pointing at it (or focusing it) shows what the wiki says in
	// a line or two; a click opens that part of the wiki beside the page. On a touch screen the
	// first tap shows the text, which has a link to the rest. Nothing shows when the wiki has
	// no words for `label`.
	let { label }: { label: string } = $props();

	// The label comes in the reader's language, the wiki is in English.
	const names = $derived([label, ...originals(label)]);
	const help = $derived.by(() => {
		const path = page.url.pathname.slice(base.length);
		for (const name of names) {
			const found = wiki.help?.find(path, name);
			if (found) return found;
		}
		return null;
	});
	const target = $derived(help ? `${help.slug}${help.id ? `#${help.id}` : ''}` : '');

	const uid = $props.id();
	let mark: HTMLElement | undefined = $state();
	let tip: HTMLElement | undefined = $state();
	let open = $state(false);
	let touched = false;
	let timer: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		wiki.loadHelp();
		return () => clearTimeout(timer);
	});

	// Often the mark sits inside the setting's <label>. Name the control by the label alone, so
	// screen readers don't read "help" as part of it.
	$effect(() => {
		const control = help && mark?.closest('label')?.control;
		if (!control || control.hasAttribute('aria-labelledby')) return;
		control.setAttribute('aria-label', label);
		return () => control.removeAttribute('aria-label');
	});

	$effect(() => {
		if (!mark || !tip) return;
		tip.showPopover();
		const at = mark.getBoundingClientRect();
		const { offsetWidth: w, offsetHeight: h } = tip;
		const below = at.bottom + 8 + h <= innerHeight || at.top - 8 - h < 0;
		tip.style.left = `${Math.max(8, Math.min(at.left + at.width / 2 - w / 2, document.documentElement.clientWidth - w - 8))}px`;
		tip.style.top = `${below ? at.bottom + 8 : at.top - 8 - h}px`;
	});
	function show(delay = 0) {
		clearTimeout(timer);
		timer = setTimeout(() => (open = true), delay);
	}
	function hide(delay = 0) {
		clearTimeout(timer);
		timer = setTimeout(() => (open = false), delay);
	}
	function read() {
		hide();
		wiki.open(target, mark);
	}

	function onclick(event: MouseEvent) {
		// Never the label's click: that would flip the switch it belongs to.
		event.preventDefault();
		event.stopPropagation();
		if (touched && !open) show();
		else read();
	}
	function onkeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' || event.key === ' ') {
			event.preventDefault();
			read();
		} else if (event.key === 'Escape' && open) {
			event.preventDefault();
			hide();
		}
	}
</script>

<svelte:window
	onscrollcapture={() => open && hide()}
	onpointerdown={(e) => open && e.target instanceof Node && !mark?.contains(e.target) && !tip?.contains(e.target) && hide()}
/>

{#if help}
	<!-- A span, not a button: a <label> hands its clicks to the first button inside it. -->
	<span
		bind:this={mark}
		role="button"
		tabindex="0"
		data-wiki-help
		aria-label="What the wiki says"
		aria-describedby={open ? `${uid}-tip` : undefined}
		class="wiki-help relative -my-1 ml-1 inline-grid size-5 shrink-0 cursor-help place-items-center rounded-full align-middle text-subtle transition-colors hover:text-accent focus-visible:text-accent"
		{onclick}
		{onkeydown}
		onpointerdown={(e) => (touched = e.pointerType !== 'mouse')}
		onpointerenter={(e) => e.pointerType === 'mouse' && show(120)}
		onpointerleave={(e) => e.pointerType === 'mouse' && hide(180)}
		onfocus={() => mark?.matches(':focus-visible') && show()}
		onblur={() => hide(120)}
	>
		<Icon name="help" size={14} />
	</span>
	{#if open}
		<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
		<span
			bind:this={tip}
			id="{uid}-tip"
			popover="manual"
			class="fixed inset-auto m-0 w-72 max-w-[calc(100vw-1rem)] cursor-default rounded-card border border-line bg-surface-2 p-3 text-left font-sans text-sm leading-snug font-normal tracking-normal text-fg normal-case shadow-card"
			onpointerenter={() => clearTimeout(timer)}
			onpointerleave={(e) => e.pointerType === 'mouse' && hide(180)}
			onclick={(e) => { e.preventDefault(); e.stopPropagation(); }}
		>
			<span class="block">{help.text}</span>
			<!-- Also a span, for the same reason. Keyboards open the wiki from the mark itself. -->
			<span role="button" tabindex="-1" class="mt-2 flex w-full cursor-pointer items-center gap-1.5 text-xs text-accent hover:underline" onclick={read}>
				<Icon name="book_open" size={13} class="shrink-0" /><span class="truncate">{help.title}</span>
			</span>
		</span>
	{/if}
{/if}
