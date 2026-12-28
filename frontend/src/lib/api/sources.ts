// Download sources: search apps the server is connected to and request books from them
// (cps/api/download_sources.py).
import { api } from "./client";

type Opts = { fetch?: typeof fetch; signal?: AbortSignal };

export type SourceKind = "ebooks" | "audiobooks";
export type SourceScope = "both" | "title" | "author";

/** A source as a user who may search it sees it. */
export interface DownloadSource {
  id: string;
  name: string;
  kind: string;
  kinds: SourceKind[];
  scopes: SourceScope[];
  /** A line the source asks CWA to show beside its results. */
  notice: string | null;
  /** A result can have several files, listed by `sources.files`. */
  picks_files: boolean;
}

/** One file a source has for a search result. */
export interface SourceFile {
  id: string;
  title: string;
  authors: string[];
  format: string;
  language: string | null;
  size: string | null;
  /** Higher downloads more easily. */
  availability: number | null;
}

export interface SourceBadge {
  label: string;
  tone: "accent" | "muted" | "warning";
}

export interface SourceResult {
  id: string;
  title: string;
  authors: string[];
  series: { name: string; index: string | null } | null;
  formats: string[];
  size: string | null;
  size_bytes: number | null;
  files: number | null;
  language: string | null;
  isbn: string | null;
  kind: SourceKind | null;
  description: string;
  badges: SourceBadge[];
  stats: { label: string; value: string }[];
  /** False when the source would refuse it; ``note`` says why. */
  requestable: boolean;
  note: string | null;
  /** Id of the library book this very likely is. */
  in_library: number | null;
  /** That book is in your own library too. */
  mine: boolean;
}

export interface SourceSearch {
  items: SourceResult[];
  page: number;
  found: number | null;
  has_more: boolean;
  source: DownloadSource;
}

export type DownloadState =
  /** Not sent to the source yet: an admin has to approve it. */
  | "waiting_approval"
  /** On the Upcoming list: no source has it yet. */
  | "looking"
  | "queued"
  | "downloading"
  | "transferring"
  | "importing"
  /** In, but hidden until an admin approves it on the Review page. */
  | "in_review"
  | "in_library"
  | "failed"
  /** By an admin; `error` holds their reason, if any. */
  | "declined"
  /** By the person who asked, or an admin. */
  | "cancelled";

export interface BookDownload {
  id: number;
  /** null: asked for by title, because no source has it. */
  source: { id: string; name: string } | null;
  /** What the person asking by title wrote. */
  note: string | null;
  item_id: string;
  /** On the Upcoming list. */
  upcoming: boolean;
  title: string;
  authors: string[];
  kind: SourceKind;
  state: DownloadState;
  /** 0..1, null before the first report. */
  progress: number | null;
  eta_seconds: number | null;
  book_id: number | null;
  error: string | null;
  /** Under way, or still waiting for an admin, and yours to stop. */
  can_cancel: boolean;
  /** Email it to the requester's e-reader once it's in the library. */
  send_to_ereader: boolean;
  user: { id: number; name: string };
  created_at: string;
  updated_at: string;
  /** Only in an admin's list of waiting requests: a library book that looks the same. */
  in_library?: number | null;
}

export interface BookDownloads {
  items: BookDownload[];
  total: number;
  active: number;
}

export interface SourcesStatus {
  can_download: boolean;
  sources: DownloadSource[];
  /** CWA has a source to search by itself, also for people who can't. */
  searchable: boolean;
  /** The signed-in user has an e-reader address. */
  can_send_to_ereader: boolean;
  /** The signed-in user's auto-send already emails every new book. */
  auto_send: boolean;
  /** Imported requests go on the requester's "Requested" shelf. */
  requested_shelf: boolean;
  /** The signed-in user's requests wait for an admin before the source gets them. */
  needs_approval: boolean;
}

export interface SourceOption {
  key: string;
  label: string;
  type: "bool";
  default: boolean;
  help: string;
}

export interface SourceInfo {
  name: string | null;
  version: string | null;
  kinds: SourceKind[];
  scopes: SourceScope[];
  options: SourceOption[];
  notice: string | null;
}

/** A source as an admin sees it. Keys never leave the server. */
export interface AdminSource extends DownloadSource {
  url: string;
  enabled: boolean;
  key_set: boolean;
  options: Record<string, boolean>;
  info: SourceInfo | null;
}

export interface SourceKindInfo {
  kind: string;
  label: string;
  description: string;
  fields: string[];
  url_hint: string;
}

export interface SourcesSettings {
  sources: AdminSource[];
  uploaders: boolean;
  requested_shelf: boolean;
  /** Requests from anyone but an admin wait for approval on the Review page. */
  approval: boolean;
  /** Every signed-in user may ask for a book by title. */
  ask_everyone: boolean;
  /** Every signed-in user may put books on the Upcoming list. */
  upcoming_everyone: boolean;
  kinds: SourceKindInfo[];
}

export interface SourceTest {
  reachable: boolean;
  key_valid: boolean;
  ready: boolean;
  detail: string | null;
  info: SourceInfo | null;
  error: string | null;
}

export type SourceChanges = Partial<
  Pick<AdminSource, "name" | "url" | "enabled" | "options">
> & { key?: string };

export const DOWNLOAD_ACTIVE: DownloadState[] = [
  "queued",
  "downloading",
  "transferring",
  "importing",
];

export const sources = {
  list: (o: Opts = {}) =>
    api.get<SourcesStatus>("/download-sources", undefined, o),
  search: (
    source: string,
    q: string,
    kind: SourceKind = "ebooks",
    page = 1,
    scope: SourceScope = "both",
    o: Opts = {},
  ) =>
    api.post<SourceSearch>(
      `/download-sources/${encodeURIComponent(source)}/search`,
      { q, kind, page, scope },
      o,
    ),
  request: (
    source: string,
    r: Pick<SourceResult, "id" | "title" | "authors" | "kind" | "isbn">,
    force = false,
    sendToEreader = false,
    fileId?: string,
    libraries?: number[],
  ) =>
    api.post<{
      download: BookDownload;
      duplicate: boolean;
      message: string | null;
    }>("/downloads", {
      source,
      item_id: r.id,
      title: r.title,
      authors: r.authors,
      kind: r.kind ?? "ebooks",
      isbn: r.isbn ?? undefined,
      force,
      send_to_ereader: sendToEreader,
      file_id: fileId,
      libraries,
    }),
  /** Every file the source has for a result, for the person to choose from. */
  files: (
    source: string,
    r: { item_id: string; title: string; authors: string[]; kind: SourceKind },
    o: Opts = {},
  ) => api.post<{ items: SourceFile[] }>(`/download-sources/${encodeURIComponent(source)}/files`, r, o),
  downloads: (
    /** `children`: only what children asked for (true), or none of it (false). */
    query: { all?: boolean; children?: boolean; active?: boolean; waiting?: boolean; limit?: number } = {},
    o: Opts = {},
  ) =>
    api.get<BookDownloads>(
      "/downloads",
      {
        all: query.all ? 1 : undefined,
        children: query.children === undefined ? undefined : Number(query.children),
        active: query.active ? 1 : undefined,
        waiting: query.waiting === undefined ? undefined : Number(query.waiting),
        limit: query.limit,
      },
      o,
    ),
  /** Ask an admin for a book no source has. */
  ask: (r: { title: string; author: string; note: string; send_to_ereader: boolean; force: boolean; libraries?: number[] }) =>
    api.post<{ download: BookDownload; duplicate: boolean }>("/downloads/ask", r),
  /** The library book a request by title is about. */
  link: (id: number, bookId: number) => api.post<BookDownload>(`/downloads/${id}/link`, { book_id: bookId }),
  approve: (id: number, fileId?: string) => api.post<BookDownload>(`/downloads/${id}/approve`, { file_id: fileId }),
  decline: (id: number, reason = "") => api.post<BookDownload>(`/downloads/${id}/decline`, { reason }),
  cancel: (id: number) => api.post<BookDownload>(`/downloads/${id}/cancel`, {}),
  isActive: (d: BookDownload) => DOWNLOAD_ACTIVE.includes(d.state),
  settings: {
    get: (o: Opts = {}) =>
      api.get<SourcesSettings>("/admin/download-sources", undefined, o),
    save: (changes: Partial<Pick<SourcesSettings, "uploaders" | "requested_shelf" | "approval" | "ask_everyone" | "upcoming_everyone">>) =>
      api.patch<SourcesSettings>("/admin/download-sources", changes),
    add: (kind: string, changes: SourceChanges) =>
      api.post<SourcesSettings>("/admin/download-sources/sources", {
        kind,
        ...changes,
      }),
    update: (id: string, changes: SourceChanges) =>
      api.patch<SourcesSettings>(
        `/admin/download-sources/sources/${encodeURIComponent(id)}`,
        changes,
      ),
    reorder: (order: string[]) =>
      api.put<SourcesSettings>("/admin/download-sources/order", { order }),
    remove: (id: string) =>
      api.delete<SourcesSettings>(
        `/admin/download-sources/sources/${encodeURIComponent(id)}`,
      ),
    test: (
      what: { source?: string; kind?: string; url?: string; key?: string },
    ) => api.post<SourceTest>("/admin/download-sources/test", what),
  },
};

