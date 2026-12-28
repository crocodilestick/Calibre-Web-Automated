import { redirect } from "@sveltejs/kit";
import { base } from "$app/paths";
import {
  ApiError,
  sources,
  type BookDownload,
  type SourceKind,
  type SourceScope,
  type SourceSearch,
  type SourcesStatus,
} from "$api";
import { cachedSearch } from "$lib/state/source-search-cache";
import type { PageLoad } from "./$types";

const KINDS: SourceKind[] = ["ebooks", "audiobooks"];
const SCOPES: SourceScope[] = ["both", "title", "author"];

export const load: PageLoad = async ({ fetch, url, parent }) => {
  const q = (url.searchParams.get("q") ?? "").trim();
  const k = url.searchParams.get("kind") as SourceKind;
  const s = url.searchParams.get("scope") as SourceScope;
  const kind = KINDS.includes(k) ? k : "ebooks";
  const scope = SCOPES.includes(s) ? s : "both";

  const { user } = await parent();
  const empty = {
    q,
    kind,
    scope,
    source: null as string | null,
    result: null as SourceSearch | null,
    error: null as { code: string; message: string } | null,
    downloads: [] as BookDownload[],
    status: null as SourcesStatus | null,
  };
  if (!user.features?.book_requests) return empty;

  let status: SourcesStatus | null = null;
  try {
    status = await sources.list({ fetch });
  } catch (e) {
    if (e instanceof ApiError && e.isUnauthorized)
      redirect(307, `${base}/login`);
    return empty;
  }
  const wanted = url.searchParams.get("source");
  const source =
    status.sources.find((x) => x.id === wanted)?.id ??
    status.sources[0]?.id ??
    null;
  if (!source) {
    // Nothing to search: only the form for asking by title, and what was asked before.
    const mine = await sources.downloads({ limit: 8 }, { fetch }).catch(() => null);
    return { ...empty, status, downloads: mine?.items ?? [] };
  }

  let result: SourceSearch | null = null;
  let error: { code: string; message: string } | null = null;
  let downloads: BookDownload[] = [];
  const [searched, listed] = await Promise.allSettled([
    q ? cachedSearch(source, q, kind, scope, fetch) : Promise.resolve(null),
    sources.downloads({ limit: 8 }, { fetch }),
  ]);
  if (searched.status === "fulfilled") result = searched.value;
  else {
    const e = searched.reason;
    if (e instanceof ApiError && e.isUnauthorized)
      redirect(307, `${base}/login`);
    error =
      e instanceof ApiError
        ? { code: e.code, message: e.message }
        : { code: "network", message: "Could not reach the server." };
  }
  if (listed.status === "fulfilled") downloads = listed.value.items;
  return { q, kind, scope, source, result, error, downloads, status };
};
