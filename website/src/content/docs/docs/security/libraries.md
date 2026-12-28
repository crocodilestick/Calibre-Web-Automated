---
title: "Libraries"
description: "A library for every person, shared ones for kids or comics, and children's accounts that see nothing else."
---

CWA keeps one copy of every book and lets each person have their own library of them. With one account and no shared library there is nothing to set up, and none of this shows.

There are two kinds:

- **Your own library.** Every adult has one. It carries their name and starts with every book. Only they add and remove books in it.
- **Shared libraries**, such as Kids, Comics or Book club. Every adult can add and remove books.

Admins set them up in **Settings → Libraries**. On a new install everyone gets a library automatically as soon as there is a second adult. If CWA already had several accounts, the page opens with **Set up everyone's libraries** and asks **Are any of these accounts for children?** Tick the children and press **Set up libraries**, or press **No, everyone shares all books**. Only after that answer does the **People** section, with **Everyone has their own library**, appear.

## Look around

CWA opens in your own library. The library menu in the top bar switches to a shared library, to another person's, or to **All books**. The choice is kept per browser, so a phone and a desktop can show different ones. When a search finds nothing in the library on screen, it says how many matches **All books** has.

## Add and remove books

- **Add to my library** is on the page of every book you don't have, and under the covers' **+**. To add several, choose **Select**, then **Library**.
- **Remove…** is on the book's page, on its edit page and in the bar for selected books. It asks what you mean and lists only what your account may do:
  - **Remove from my library**, or from a shared one, takes the book out of that library only. It stays out, even if the library's rules match it or a copy of the file turns up again.
  - **Hide for me** is offered here to children, who can't change a shared library. It does the same as the button below.
  - **Delete from CWA** deletes the book and its files for everybody, after a second question. If someone else has the book, only an admin can.
- **Hide for me**, on the book's page and in the bar for selected books, hides a book from you alone: it leaves your lists and shelves, and your Kobo at the next sync. It stays in its libraries and search still finds it. Bring it back with **Unhide**, from **Hidden** in the sidebar.

Editing a book's details changes them for everyone who has it, because there is one copy.

New books ask **Add to** when you upload, follow a web story or request a book. CWA remembers your last choice.

## Put a book in someone else's library

You can pick another adult's library too. They get an offer under the inbox symbol in the top bar and choose **Add** or **No thanks**. Until they answer, the book isn't in their library, on their e-reader or in their email. **Always accept from …** skips the question for that person; your [settings](/docs/use/profile/) list who you accept from.

A child's library and a shared one get the book at once.

## Keep yours private

Turn on **Private** under **My library** in your settings. Nobody can open your library then, and books that are only in it stay hidden from everyone except admins. If someone requests one of those books, CWA fetches it as if it were new.

## Children

For a new account, choose **Settings → Users → Add user**, turn on **This is a child’s account** and tick the libraries under **Shared libraries they see**. For an existing one, find it under **People** in **Settings → Libraries** and set it to **Child**. A child:

- sees its own library, which starts empty, and the ticked ones. **My books** in the library menu shows them all together;
- gets no name, count or link that hints at other books, in the app, OPDS, KOReader or on a Kobo;
- sees only their own shelves. **Public** shelves are for adults;
- can't edit or delete books, and can't follow [web stories](/docs/use/web-stories/);
- can upload books if you leave **Upload books** on in their permissions. You look at them first, see below;
- can ask for a book. The answer is always "Asked. A grown-up will have a look."

Admins find the requests in the inbox in the top bar and under **Review → Kids**. Tick **Who answers when they ask for a book or upload one** to let another adult answer as well, from their own inbox. If the book is in CWA already, one tap puts it in the child's library.

### What a child uploads

- **Check their uploads first:** on for every child until you turn it off. An uploaded book waits in the inbox and under **Review → Kids**, and the child can't see it anywhere, on their devices either. The upload page tells them that a grown-up will have a look first, and lists what still waits.
- **Add to Sam's library** hands the book over (with the child's name). **Not for Sam** keeps it in CWA for the adults, and the child sees "Request denied by" and the name of who said no. You can still add it to their library later, from the book's page. If the child uploads it again, you're asked again.
- A shared library doesn't take the book in by its rules before you've said yes.
- With the switch off, uploads go straight into the child's library.

Books you add to a child's library yourself, or drop into their folder, never wait.

The Guest account can be limited to ticked libraries in the same way. An admin's account can't be a child's.

## Shared libraries

**Settings → Libraries → New library** asks for:

- **Name:** also names the library's folders. Rename the library later and its folder is renamed as well.
- **Which books are in it?** The ones people add, plus any that match the rules you set.
- **Which children see it?** Tick them here, or later under **People**. Every adult can open it anyway.
- **Its folders:** where to drop files that should go straight into this library.
- **Create this folder too:** makes its folder inside the originals folder. Leave it off if you only use the ingest folder.

**Also add books that match rules** fills the library by itself, by tag, author, language, format and more, now and later. The rules work like those of a [magic shelf](/docs/use/shelves/), but a rule CWA can't apply shows no books and can't be saved.

Deleting a library never deletes a book. **In no library**, at the bottom of **Settings → Libraries**, lists the books that are in nobody's library.

## Drop folders

Every library has a folder of the same name inside the ingest folder and the originals folder. See [Add books straight to a library](/docs/use/adding-books/#add-books-straight-to-a-library).

## E-readers and email

Kobo sync, KOReader, OPDS and automatic emails follow your own library, whatever the menu shows. A child's devices also get the ticked shared libraries. If your Kobo syncs only selected shelves, the shelves decide.

Removing a book that is on your Kobo takes it off the device at the next sync; the popup says so first. Add it again and it returns with your reading position.

**Only show books tagged** and **Hide books tagged** in **Settings → Users** still apply on top of all this.

## Three ways to set it up

### Two adults

1. Create an account for each of you in **Settings → Users**. From the second one on, everybody has their own library.
2. Each of you removes the books you don't want in yours: **Select** them in the stacks, then **Remove…**.
3. To pass a book on, tick the other person under **Add to** when you upload or request it. If you trust each other's taste, choose **Always accept from …** once.

Books dropped loose into the ingest folder go to both of you. A file in `sam/` goes to Sam only.

### Children

1. In **Settings → Libraries**, choose **New library** and call it `Young readers`. Turn on **Also add books that match rules** to fill it from tags you already use, or add books by hand. Tags aren't age ratings: shops put `Young Adult` on books for older teens too, so check what a rule adds.
2. Add each child under **Settings → Users → Add user** with **This is a child’s account** on and `Young readers` ticked. For an account you already have, choose **Child** in **Settings → Libraries**, then **What they see**.
3. **Check their uploads first** is on. Under **Who answers when they ask for a book or upload one**, tick any adult besides the admins who should answer too.
4. Drop files for all of them into `Young readers/`, and files for one child into the folder with that child's name.

A child who has had enough of a shared book chooses **Remove…**, then **Hide for me**. The others keep it.

### One person, sorted by genre

1. Create a shared library per genre, such as `Comics` and `Cookbooks`, each with a rule on the tag or the format.
2. Switch between them in the library menu; **All books** shows everything.

New books that match a rule join by themselves, whichever folder they came from. A file dropped into `Comics/` joins that library even when no rule matches it.

## When a book isn't where you expect it

- **You can't find it:** choose **All books** in the library menu. If it's there, press **Add to my library** on its page.
- **A child can't see it:** it has to be in the child's own library or in a shared one ticked under **What they see**. Their upload may still wait under **Review → Kids**, they may have hidden the book (it's under **Hidden** in their account), or **Only show books tagged** or **Hide books tagged** in their account leaves it out.
- **A dropped file went to every adult:** its folder didn't match a library. The first folder below the ingest or originals folder must have the library's name. Capital letters, spaces, underscores, hyphens and dots may differ. Add the book to the right library from its page.
- **It left your Kobo:** it's no longer in your library, or your Kobo syncs only selected shelves and the book isn't on one. Put it back and it returns at the next sync.
- **Someone else doesn't have the book you gave them:** they haven't answered the offer in their inbox yet, or they chose **No thanks**.

## Turn it off

**Everyone has their own library** in **Settings → Libraries** takes the adults' libraries away again. The books stay and everyone sees all of them. Shared libraries and children's accounts keep working.
