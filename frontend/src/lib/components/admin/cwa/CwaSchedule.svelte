<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { CwaForm } from '$lib/cwa-form.svelte';
	import { HOURS, SCHEDULE_GROUPS, WEEKDAYS, dayForSchedule, describeSchedule, scheduleNeeds } from '$lib/cwa-settings';

	// A schedule stored as <key>, <key>_day and <key>_hour.
	let { form, key, label, hint = '', disabled = false }: { form: CwaForm; key: string; label: string; hint?: string; disabled?: boolean } = $props();

	const kind = $derived(form.str(key));
	const needs = $derived(scheduleNeeds(kind));
	const day = $derived(dayForSchedule(kind, form.str(`${key}_day`)));
	const hour = $derived(Number(form.values[`${key}_hour`] ?? 0));
</script>

<fieldset class="rounded-md border border-line bg-surface-2/40 p-3 sm:col-span-2" {disabled}>
	<legend class="px-1 text-sm">{label}<WikiHelp {label} /></legend>
	<div class="flex flex-wrap items-end gap-3">
		<label class="text-xs text-muted">How often
			<select class="input mt-1 min-w-52" name={key} value={kind}
				onchange={(e) => {
					const next = e.currentTarget.value;
					form.set(key, next);
					if (next === 'weekly' || next === 'monthly') form.set(`${key}_day`, dayForSchedule(next, form.str(`${key}_day`)));
				}}>
				{#each SCHEDULE_GROUPS as g (g.label)}
					<optgroup label={g.label}>
						{#each g.options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
					</optgroup>
				{/each}
			</select>
		</label>
		{#if needs.weekday}
			<label class="text-xs text-muted">Day of the week
				<select class="input mt-1 w-36" name="{key}_day" value={day} onchange={(e) => form.set(`${key}_day`, e.currentTarget.value)}>
					{#each WEEKDAYS as d (d.value)}<option value={d.value}>{d.label}</option>{/each}
				</select>
			</label>
		{:else if needs.monthday}
			<label class="text-xs text-muted">Day of the month
				<select class="input mt-1 w-24" name="{key}_day" value={day} onchange={(e) => form.set(`${key}_day`, e.currentTarget.value)}>
					{#each Array.from({ length: 28 }, (_, i) => String(i + 1)) as d (d)}<option value={d}>{d}</option>{/each}
				</select>
			</label>
		{/if}
		{#if needs.hour}
			<label class="text-xs text-muted">Time of day
				<select class="input mt-1 w-28" name="{key}_hour" value={String(hour)} onchange={(e) => form.set(`${key}_hour`, Number(e.currentTarget.value))}>
					{#each HOURS as h (h.value)}<option value={h.value}>{h.label}</option>{/each}
				</select>
			</label>
		{/if}
	</div>
	<p class="mt-2 text-xs text-subtle">{describeSchedule(kind, day, hour, form.tz)} {hint}</p>
</fieldset>
