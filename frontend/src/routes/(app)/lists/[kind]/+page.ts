import { lists, type DownloadUser, type ListSort } from "$api";
import { apiLoad } from "$lib/load";
import { pageFrom, sortFrom } from "$lib/paging";
import { LISTS, listKindFrom } from "../kinds";
import type { PageLoad } from "./$types";

export const load: PageLoad = async ({
  fetch,
  params,
  url,
  parent,
  depends,
}) => {
  depends("app:list");
  const kind = listKindFrom(params.kind);
  const allowed = (LISTS[kind].sorts ?? []).map((s) => s.value as ListSort);
  const rawUser = Number(url.searchParams.get("user_id"));
  const user_id =
    kind === "downloads" && Number.isInteger(rawUser) && rawUser > 0
      ? rawUser
      : undefined;
  const listCall = apiLoad(() =>
    lists.get(
      kind,
      {
        page: pageFrom(url),
        sort: sortFrom(url, allowed),
        user_id,
        unread:
          kind === "discover" && url.searchParams.get("unread") === "1"
            ? 1
            : undefined,
      },
      { fetch },
    ),
  );
  let users: DownloadUser[] = [];
  if (kind === "downloads" && (await parent()).user.role.admin) {
    // The reader picker; a failure only hides it.
    users = await lists
      .downloadUsers({ fetch })
      .then((r) => r.items)
      .catch(() => []);
  }
  return { kind, list: await listCall, users };
};
