<script lang="ts">
	import { copyText } from '$lib/clipboard';
	import Icon from '$lib/components/Icon.svelte';
	import { inSentence } from '$lib/i18n';

	/** An address or name to type into a reading app, with a Copy button. */
	let { label, value }: { label: string; value: string } = $props();
	let copied = $state(false);
	let failed = $state(false);

	async function copy() {
		try {
			await copyText(value);
			copied = true;
			failed = false;
			setTimeout(() => (copied = false), 2000);
		} catch {
			failed = true;
		}
	}
</script>

<div class="text-sm">
	<span>{label}</span>
	<div class="mt-1 flex items-center gap-2">
		<code class="input min-w-0 flex-1 overflow-x-auto font-mono whitespace-nowrap">{value}</code>
		<button type="button" class="btn-outline shrink-0" onclick={copy} aria-label="Copy {inSentence(label)}">
			<Icon name={copied ? 'check' : 'file'} size={16} />{copied ? 'Copied' : 'Copy'}
		</button>
	</div>
	{#if failed}
		<p class="mt-1 text-xs text-subtle" role="status">Couldn't copy here. Select the text and copy it by hand.</p>
	{/if}
</div>
