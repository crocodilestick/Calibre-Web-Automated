import { api, type RequestOptions } from "./client";
import type { BookListItem, BookSort, SortedPaged } from "./types";

type Opts = Pick<RequestOptions, "fetch" | "signal">;

export type ListKind =
  | "archived"
  | "hot"
  | "rated"
  | "discover"
  | "read"
  | "unread"
  | "downloads";
export const LIST_KINDS: readonly ListKind[] = [
  "archived",
  "hot",
  "rated",
  "discover",
  "read",
  "unread",
  "downloads",
];

/** hot sorts by download count; discover is always "random"; the rest take BookSort. */
export type ListSort = BookSort | "hotdesc" | "hotasc" | "random";

export interface BookList extends SortedPaged<BookListItem> {
  kind: ListKind;
  sort: ListSort;
  /** downloads only: whose downloads these are. */
  user?: { id: number; name: string };
}

export interface DownloadUser {
  id: number;
  name: string;
  count: number;
}

export const lists = {
  /** GET /lists/<kind>. 404 when the list is hidden by the user's sidebar settings;
   * downloads of another user (user_id) is admin only (403). */
  get: (
    kind: ListKind,
    params: {
      page?: number;
      per_page?: number;
      sort?: ListSort | "stored";
      user_id?: number;
      /** discover only: leave out finished books (#598). */
      unread?: 1;
    } = {},
    opts?: Opts,
  ) => api.get<BookList>(`/lists/${kind}`, { ...params }, opts),
  /** Admins: every user who downloaded something, with counts. */
  downloadUsers: (opts?: Opts) =>
    api.get<{ items: DownloadUser[] }>(
      "/lists/downloads/users",
      undefined,
      opts,
    ),
};
