# Stats visualisation library

Night Shelf chart elements made for the stats page redesign (December 2026). Four mockups,
each a self-contained HTML page that runs on shared sample data shaped like the
`/api/v1/cwa/stats*` responses. Nothing here is part of the SvelteKit build; it's a parts bin
to port from when a page needs a chart.

The merged design is live at `/admin/stats`: components in `src/lib/components/stats/`,
data shaping in `src/lib/stats/` (tests in `shape.test.ts`). Demo data: `dev/ui-demo/stats_seed.py`.

| Mockup | Idea | Page |
|---|---|---|
| The Stacks | every chart drawn as books on walnut shelves | `built/stacks.html` |
| Brass Orrery | brass instruments: dials, clocks, counters, an orrery | `built/orrery.html` |
| Lamplight | calm: a finding headline per tab, small multiples | `built/lamplight.html` |
| Merged | **the chosen design**: Lamplight base with parts of the other two | `built/merged.html` |

Open a page in a browser; tabs are `#activity`, `#library`, `#api`, `#system`. Hovering any
mark shows its value (`data-tip` attributes, handled in `src/common.js`).

## Files

- `src/data.js`: seeded sample data (`STATS`), the event list `EV`, palette `PAL`/`SLOTS`, 30-day `DAYS`.
- `src/common.js`: `$`, `fmt`, `esc`, tooltip, `lamp()` sequential ramp, `fig()` resize-aware SVG drawing, `arcs()` donut paths, `tabs()` hash routing.
- `src/base.css`: Night Shelf tokens, spine, plank, spine tabs, cards, legend, tooltip.
- `src/<name>.src.html`: each mockup; `python3 src/build.py` inlines the shared files into `built/`.

## Palette

Eight bookbinding hues, validated with the dataviz skill's validator on `#15241f` and
`#0e1a17` (lightness band, chroma, colour-blind separation of neighbours, contrast).
Use them in this order and keep a colour on its entity, not its rank.

| Slot | Name | Hex | Used for |
|---|---|---|---|
| 1 | brass | `#c7922e` | downloads, EPUB, Web UI |
| 2 | verdigris | `#14a596` | reads, KEPUB, conversions |
| 3 | madder | `#d65f55` | send to e-reader, PDF, removals |
| 4 | lapis | `#6a8ae0` | logins, AZW3, enforcement |
| 5 | moss | `#78a84f` | Kobo sync |
| 6 | heather | `#b07cc6` | searches, EPUB fixes |
| 7 | copper | `#c46f35` | OPDS |
| 8 | sky | `#44a9cc` | spare |

Sequential (heatmaps): `lamp(t)`, from ground `#1b2d27` to brass glow `#f0c766`.
The UI accent `#e0b04a` is too light for data marks; use slot 1.

## Elements

Element ids are the containers in each `src/*.src.html`; the drawing code sits next to the id in the page's script.

### Totals and services

| Element | Mockup | Id | Form |
|---|---|---|---|
| Totals as spines on a plank | Stacks | `#tbooks` | spine heights by rank, number on the cloth |
| Odometer counters | Orrery | `#odos` | digit boxes |
| Ledger with sparklines and "+N this month" | Merged | `#ledger` | number row, 30-day sparkline per total |
| Services lamp list | Stacks, Merged | `#lamps` | glowing brass/green/grey lamps with state |
| Service jewels | Orrery | `#jewels` | round indicator jewels |
| One-line service status | Lamplight | `.status` | sentence |

### Activity (`/cwa/stats/activity`)

| Element | Mockup | Id | Dataset | Form |
|---|---|---|---|---|
| KPI tiles with sparklines | Stacks | `#akpi` | `dashboard.totals`, `timeline` | tile + area sparkline |
| Day spines on a shelf | Stacks | `#days` | `dashboard.timeline` | stacked columns as book spines, toggle legend |
| Small multiples per event | Lamplight | `#sm` | `dashboard.timeline` | mini area charts, shared x, own y, average line |
| Stacked area with crosshair | Orrery | `#area` | `dashboard.timeline` | stacked area |
| Lit bookcase heatmap | Stacks | `#heat` | `hourly_heatmap` | 7×24 cells in a wooden case |
| Radial 24-hour clock | Orrery | `#clock` | `hourly_heatmap` | rings = weekdays, sectors = hours |
| Month calendar + hour strip | Lamplight | `#cal`, `#hstrip` | `timeline`, `hourly_heatmap` | calendar heatmap |
| Radial event mix | Orrery | `#mix` | `dashboard.event_breakdown` | concentric radial bars |
| Reader pile | Stacks | `#users` | `dashboard.top_users` | lying books + sparkline |
| Reader event mix | Lamplight | `#users` | `dashboard.top_users` | 100% stacked bar per user |
| Lollipop ranking | Orrery | `#users`, `#books` | `top_users`, `top_books` | lollipops |
| Covers with bookmark ribbons | Stacks | `#covers` | `dashboard.top_books` | generated covers, ribbon = hits |
| Covers in a table | Lamplight | `#books` | `dashboard.top_books` | thumbnail + bar |
| Donuts | Stacks, Orrery | `#donuts`, `#tri` | `device_breakdown`, `discovery_sources`, `format_preferences` | donut / thin ring |
| Waffles | Lamplight | `#waffles` | same three | 10×10 waffle |
| Books-finished piles | Stacks | `#vel` | `reading_velocity` | stacked little books per week |
| Smooth line | Orrery | `#vel`, `#sess` | `reading_velocity`, `session_duration` | curve with dots |
| Search gauge | Stacks, Orrery | `#search`, `#gauge` | `search_success` | half-ring / needle dial |
| Search bullet | Lamplight | `.bullet` | `search_success` | bullet vs last period |
| Shelf traffic | Stacks / Orrery | `#shelves` | `shelf_activity` | diverging bars / dumbbell |
| Failed logins | all | `#fails` | `failed_logins` | table, red past 3 tries |

### Library (`/cwa/stats/library`)

| Element | Mockup | Id | Dataset | Form |
|---|---|---|---|---|
| Growth area + arrival spines | Stacks | `#growth`, `#gdays` | `library_growth` | two charts sharing x |
| Step line with arrival pins | Orrery | `#growth` | `library_growth` | step line |
| Size area + daily columns | Lamplight, Merged | `#growth` | `library_growth` | area over columns |
| Star histogram | Stacks | `#stars` | `rating_statistics` | bars |
| Star lollipops | Orrery, Merged | `#stars` | `rating_statistics` | lollipops |
| Ratings 100% bar | Lamplight | `#rmix` | `rating_statistics` | stacked bar |
| Series shelves with gaps | Stacks | `#series` | `series_completion` | spines, dashed missing slots |
| Series ring gauges | Orrery | `#rings` | `series_completion` | ring per series |
| Series volume cells | Lamplight, Merged | `#series` | `series_completion` | cell per volume |
| Import flows sankey | Stacks, Lamplight | `#flows` | `import_source_flows` | sankey into EPUB |
| EPUB orrery | Orrery | `#orb` | `import_source_flows` | formats orbit an EPUB sun |
| Publication-year spines | Stacks | `#yrs` | `publication_years` | thin columns coloured by era |
| Publication-year dots | Orrery, Merged | `#yrs`/`#dots` | `publication_years` | one dot per book, Stacks' subheader in Merged |
| Five-year histogram | Lamplight | `#yrs` | `publication_years` | columns |
| Formats as lying books | Stacks | `#fmts` | `library_formats` | horizontal books |
| Formats treemap | Orrery | `#tree` | `library_formats` | treemap |
| Most fixed, dot per fix | Orrery, Merged | `#fixed` | `most_fixed_books` | dots |
| Fix types pile | Stacks | `#fixtypes` | (needs `fixes_applied` parsed) | lying books |

### API (`/cwa/stats/api`)

| Element | Mockup | Id | Dataset | Form |
|---|---|---|---|---|
| Clients as one long shelf | Stacks | `#usage` | `usage_breakdown` | proportional spines |
| Endpoint pile | Stacks | `#eps` | `endpoint_frequency` | lying books by category |
| Endpoint table with lollipops/bars | Orrery, Lamplight | `#eps` | `endpoint_frequency` | table |
| Sunburst | Orrery | `#sun` | `usage_breakdown` + `endpoint_frequency` | clients inside, endpoints outside |
| Rose of the clock | Orrery | `#rose` | `timing_heatmap` (summed by hour) | polar bars |
| Stacked hourly columns | Lamplight | `#hcols` | `timing_heatmap` | stacked by client (split is illustrative; the API has no per-client hourly split yet) |
| Request bookcase heatmap | Stacks | `#apiheat` | `timing_heatmap` | 7×24 |

### Machinery (history tabs)

| Element | Mockup | Id | Dataset | Form |
|---|---|---|---|---|
| Day-by-day strips | Stacks, Merged | `#streams` | daily counts per history table | 30 squares per service |
| Seismograph | Orrery | `#seis` | same | spike trace per service |
| Small-multiple columns | Lamplight | `#ssm` | same | columns per service |
| Log timeline | Stacks, Orrery | `#log` | latest rows across tables | dot timeline |
| History with filter tabs | Lamplight, Merged | `#htable` | `/cwa/stats/<history tab>` | table |
| History as spine buttons | Stacks | `#hist` | row counts | spines |

## Data gaps found while mocking (closed)

All three now come from `/api/v1/cwa/stats/<tab>` (same `days` / `start_date` / `end_date` / `user_id` params):

- Daily counts per Machinery service: new `system` tab, `service_daily` = `{days: [YYYY-MM-DD], services: [{service, label, total, counts}]}`; `service` is `imports`, `conversions`, `enforcement`, `epub_fixes`; `counts` aligned with `days`, empty days 0.
- Per-client hourly API split: `api` tab, `client_hourly` = `{hours: [0..23], clients: [{client, total, counts[24]}]}`; clients are the `usage_breakdown` categories and totals match it.
- Change vs previous period per activity event type: `activity` tab, `event_changes` = `{current: {start, end}, previous: {start, end}, events: [{event_type, current, previous, change, change_pct}]}`; previous is the equally long period just before; `change_pct` is null when previous is 0. Default range (30 days) gives month on month.
