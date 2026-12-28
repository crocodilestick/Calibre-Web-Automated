import { error } from "@sveltejs/kit";
import { LIST_KINDS, type ListKind } from "$api";
import type { SortOption } from "$lib/sorts";
import { BOOK_SORTS } from "$lib/sorts";

export interface ListInfo {
  /** Sidebar link and <title>. */
  label: string;
  /** Night Shelf heading, the brass italic accent between asterisks. */
  heading: string;
  empty: string;
  /** null: the list has one fixed order. */
  sorts: SortOption<string>[] | null;
}

export const HOT_SORTS: SortOption<string>[] = [
  { value: "hotdesc", label: "Most downloaded" },
  { value: "hotasc", label: "Least downloaded" },
];

/** Best rated opens with the most stars first, so that order leads its menu. */
const BEST_FIRST = BOOK_SORTS.find((s) => s.value === "ratingdesc")!;

export const LISTS: Record<ListKind, ListInfo> = {
  hot: {
    label: "Hot books",
    heading: "Most *borrowed*",
    empty: "Nothing has been downloaded yet.",
    sorts: HOT_SORTS,
  },
  rated: {
    label: "Best rated",
    heading: "Best *rated*",
    empty: "Nothing has four stars or more yet.",
    sorts: [BEST_FIRST, ...BOOK_SORTS.filter((s) => s !== BEST_FIRST)],
  },
  discover: {
    label: "Discover",
    heading: "Pulled at *random*",
    empty: "The shelves are empty, so there is nothing to discover.",
    sorts: null,
  },
  read: {
    label: "Read",
    heading: "Already *read*",
    empty: "Nothing marked as read yet.",
    sorts: BOOK_SORTS,
  },
  unread: {
    label: "Unread",
    heading: "Still *unread*",
    empty: "Nothing left unread. Well done.",
    sorts: BOOK_SORTS,
  },
  archived: {
    label: "Hidden",
    heading: "Hidden *from view*",
    empty: "Nothing hidden. Hide for me on a book’s page puts it here.",
    sorts: BOOK_SORTS,
  },
  downloads: {
    label: "Downloaded",
    heading: "Taken *home*",
    empty: "No downloads yet.",
    sorts: BOOK_SORTS,
  },
};

export function listKindFrom(value: string): ListKind {
  if (!(LIST_KINDS as readonly string[]).includes(value))
    error(404, { message: "No such list" });
  return value as ListKind;
}
