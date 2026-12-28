<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { CwaForm } from '$lib/cwa-form.svelte';
	import { NUMBERS } from '$lib/cwa-settings';

	let { form, key, label, hint = '', disabled = false }: { form: CwaForm; key: string; label: string; hint?: string; disabled?: boolean } = $props();
	const spec = $derived(NUMBERS[key]);
	const error = $derived(form.errors[key]);
</script>

<label class="block text-sm">
	<span class="block">{label}<WikiHelp {label} /></span>
	<span class="mt-1 flex items-center gap-2">
		<input class="input w-32" type="number" min={spec.min} max={spec.max} step={spec.step} {disabled}
			name={key} aria-invalid={!!error} value={form.values[key] as number}
			oninput={(e) => form.set(key, e.currentTarget.valueAsNumber)} />
		{#if spec.unit}<span class="text-xs text-muted">{spec.unit}</span>{/if}
	</span>
	{#if error}
		<span class="mt-1 block text-xs text-danger">{error}</span>
	{:else}
		<span class="mt-1 block text-xs text-subtle">{hint ? `${hint} ` : ''}Range {spec.min} to {spec.max}, default {spec.default}.</span>
	{/if}
</label>
