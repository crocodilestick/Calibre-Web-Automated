--
-- PostgreSQL database dump
--


-- Dumped from database version 18.7 (Debian 18.7-1.pgdg13+5)
-- Dumped by pg_dump version 18.7 (Debian 18.7-1.pgdg13+5)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--

COPY public.annotation_positions (id, annotation_id, user_id, book_file_id, format, pos0, pos1, status, converter_version, extras, created_at, updated_at) FROM stdin;
1	1	1	\N	cfi	epubcfi(/6/6!/4/2/8,/7:68,/7:98)	\N	exact	\N	\N	2026-12-26 12:00:00.047792+00	2026-12-26 12:00:00.047792+00
2	2	2	\N	cfi	epubcfi(/6/6!/4/2/8,/7:68,/7:98)	\N	exact	\N	\N	2026-12-26 12:00:00.185613+00	2026-12-26 12:00:00.185613+00
3	3	1	\N	cfi	epubcfi(/6/6!/4/2/6,/5:8,/5:27)	\N	exact	\N	\N	2026-12-26 12:00:00.269457+00	2026-12-26 12:00:00.269457+00
6	8	1	1	pdf	{}	\N	exact	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00
7	9	1	7	cfi	epubcfi(/6/8!/4/2,/1:0,/1:9)	\N	repaired	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00
\.

COPY public.annotations (id, user_id, book_id, text, color, style, note, chapter_title, created_at, updated_at, origin, version, deleted_at, device_created_at, device_updated_at, source_created_at, starred_at, content_updated_at) FROM stdin;
1	1	6	for it flashed across her mind	yellow	highlight	jack note	CHAPTER I	2026-12-26 12:00:00.047792+00	2026-12-26 12:00:00.047792+00	web	1	\N	\N	\N	\N	\N	\N
2	2	6	for it flashed across her mind	yellow	highlight	maria note	CHAPTER I	2026-12-26 12:00:00.185613+00	2026-12-26 12:00:00.185613+00	web	1	\N	\N	\N	\N	\N	\N
3	1	1	I have seldom heard	#ff0000	underline	\N	\N	2026-12-26 12:00:00.269457+00	2026-12-26 12:00:00.269457+00	web	1	\N	\N	\N	\N	\N	\N
7	1	6	gone	yellow	highlight	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	web	1	2026-12-26 12:17:33.847178+00	\N	\N	\N	\N	\N
8	1	2	in a pdf	#38BDF8	highlight	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	web	1	\N	\N	\N	\N	\N	\N
9	1	6	two\nlines\tand a \\ slash	pink	highlight		\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	web	1	\N	\N	\N	\N	\N	\N
\.

COPY public.audiobook_progress (user_id, book_id, percentage, current_file_id, position_seconds, updated_at, revision, captured_at, operation_id, manifest_revision, client_kind) FROM stdin;
1	4	25	4	30	2026-12-26 12:00:00.437+00	1	2026-12-26 12:00:00.437+00	\N	\N	\N
\.

COPY public.authors (id, name, sort_name, description, has_photo, last_enriched_at, birth_date, birth_year, death_date, death_year, website, genres, influences, metadata_provider, metadata_provider_id, metadata_provider_pinned, gender) FROM stdin;
1	Arthur Conan Doyle	Doyle, Arthur Conan	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
2	Franz Kafka	Kafka, Franz	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
3	Nora Vane	\N	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
4	Jane Austen	Austen, Jane	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
5	Lewis Carroll	Carroll, Lewis	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
6	Charles Dickens	Dickens, Charles	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
7	John Tenniel	\N	\N	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N
\.

COPY public.book_authors (book_id, author_id, display_order) FROM stdin;
1	1	0
3	2	0
4	3	0
5	4	0
8	6	0
6	5	0
6	7	1
\.

COPY public.book_covers (book_id, medium, source, origin, width, height, updated_at, dormant_since) FROM stdin;
2	ebook	extracted	embedded	626	834	2026-12-26 11:59:03.21+00	\N
1	ebook	extracted	embedded	668	1000	2026-12-26 11:59:03.348+00	\N
3	ebook	extracted	embedded	1600	2400	2026-12-26 11:59:15.203+00	\N
5	ebook	extracted	embedded	1500	2114	2026-12-26 11:59:27.558+00	\N
7	ebook	extracted	embedded	300	450	2026-12-26 11:59:39.295+00	\N
6	ebook	extracted	embedded	800	1104	2026-12-26 11:59:51.479+00	\N
8	ebook	extracted	embedded	660	990	2026-12-26 11:59:51.53+00	\N
\.

COPY public.book_custom_metadata_values (book_id, field_id, value_text, value_number, value_date, value_boolean, updated_at) FROM stdin;
6	1	Top left	\N	\N	\N	2026-12-26 11:59:58.936+00
\.

COPY public.book_file_hash_history (id, book_file_id, file_hash, reason, created_at) FROM stdin;
1	2	751342416fcb981d36d24732b5497f9d	file_write	2026-12-26 12:00:09.874405+00
2	3	b208a7b085ed72b315dc87729bbd7cd5	file_write	2026-12-26 12:00:09.977358+00
3	5	872aa09b35a603d91266deb6bca8b266	file_write	2026-12-26 12:00:10.079878+00
4	7	648d532e2f2bee14e6929949ec2ad4d0	file_write	2026-12-26 12:00:10.286067+00
5	10	48f701b18575dd10cbb3c470d40642e1	file_write	2026-12-26 12:00:10.345777+00
6	1	f100bc6a677136107d5c7f006e2071d3	file_write	2026-12-26 12:00:10.424825+00
7	4	0053dd0291203311798ce8bcaa6d543e	file_write	2026-12-26 12:00:10.476425+00
8	6	29350f85876528dc2443be7e8085091a	file_write	2026-12-26 12:00:10.584443+00
\.

COPY public.book_files (id, book_id, library_folder_id, absolute_path, rel_path, ino, size_bytes, mtime, file_hash, format, role, sort_order, duration_seconds, created_at, updated_at, is_fixed_layout, public_id, media_overlay_available, media_overlay_duration_seconds, media_overlay_checked_at, chapter_write_provenance) FROM stdin;
8	7	2	/books/other/Zine/Zine 01.cbz	Zine/Zine 01.cbz	878781	3327	2026-12-26 11:58:50.209+00	17ae31f83c71f0de7cb0cca4aef6dd9e	cbz	content	0	\N	2026-12-26 11:59:39.263684+00	2026-12-26 11:59:39.263684+00	\N	7a2efa33-9272-410e-a7cc-dd7f583b34cc	f	\N	\N	\N
9	6	1	/books/fiction/Lewis Carroll/Alice/alice.mobi	Lewis Carroll/Alice/alice.mobi	878760	190274	2026-12-26 11:58:47.433+00	d10b5a96aff5bbc41c11acc61296f836	mobi	content	1	\N	2026-12-26 11:59:51.268014+00	2026-12-26 11:59:51.268014+00	\N	9502165f-5f0e-4c53-a1f6-9b755246cbab	f	\N	\N	\N
2	1	1	/books/fiction/Arthur Conan Doyle/Sherlock Holmes/sherlock_holmes.epub	Arthur Conan Doyle/Sherlock Holmes/sherlock_holmes.epub	878835	379498	2026-12-26 12:00:09.941+00	b1b9f82b4a194eb3f80e623ba98adcd5	epub	content	0	\N	2026-12-26 11:59:03.027833+00	2026-12-26 12:00:09.953+00	f	d72750f8-c835-420d-bf35-c88de80ea7ab	f	\N	2026-12-26 11:59:03.027+00	\N
3	3	1	/books/fiction/Franz Kafka/Metamorphosis/metamorphosis.epub	Franz Kafka/Metamorphosis/metamorphosis.epub	878836	108397	2026-12-26 12:00:10.025+00	00306b8149fbe0b875c2f754049f3632	epub	content	0	\N	2026-12-26 11:59:15.082034+00	2026-12-26 12:00:10.035+00	f	bfeb9403-62b6-4db2-ab82-628445927aa2	f	\N	2026-12-26 11:59:15.081+00	\N
5	5	1	/books/fiction/Jane Austen/Pride and Prejudice/pride_and_prejudice.epub	Jane Austen/Pride and Prejudice/pride_and_prejudice.epub	878769	24842708	2026-12-26 12:00:10.233+00	59e36bdafcac8c81b9f2376aa708a2b3	epub	content	0	\N	2026-12-26 11:59:27.15917+00	2026-12-26 12:00:10.259+00	f	7ede9ae4-c8c1-48bf-85ad-85cf75ade223	f	\N	2026-12-26 11:59:27.157+00	\N
7	6	1	/books/fiction/Lewis Carroll/Alice/alice.epub	Lewis Carroll/Alice/alice.epub	878772	186276	2026-12-26 12:00:10.317+00	4c7e5c4fd44bb3f3a7679f954842a667	epub	content	0	\N	2026-12-26 11:59:39.25931+00	2026-12-26 12:00:10.322+00	f	74efd63e-9ea3-466c-bb76-04c87682aeb9	f	\N	2026-12-26 11:59:39.258+00	\N
10	8	1	/books/fiction/Charles Dickens/A Christmas Carol/christmas_carol.epub	Charles Dickens/A Christmas Carol/christmas_carol.epub	878759	641484	2026-12-26 12:00:10.373+00	a53bbd2ec273b70bc4c92dcff9f9705b	epub	content	0	\N	2026-12-26 11:59:51.341381+00	2026-12-26 12:00:10.381+00	f	041f42eb-fd6c-4ace-afb3-203a26bc056b	f	\N	2026-12-26 11:59:51.34+00	\N
1	2	2	/books/other/Manual/Manual.pdf	Manual/Manual.pdf	878763	1373	2026-12-26 12:00:10.437+00	1d85f64246d31a54be801b4ec7f53cec	pdf	content	0	\N	2026-12-26 11:59:03.026894+00	2026-12-26 12:00:10.444+00	\N	bff4daa5-7eae-4151-8458-383dd178f340	f	\N	\N	\N
4	4	2	/books/other/Audio Tale/01.mp3	Audio Tale/01.mp3	878777	480613	2026-12-26 12:00:10.569+00	47d4327a1e3c9c96f6c680f83ef9a626	mp3	content	0	60	2026-12-26 11:59:15.15979+00	2026-12-26 12:00:10.578+00	\N	18e4d1d3-4aac-4170-b9f5-f02d43781c29	f	\N	\N	\N
6	4	2	/books/other/Audio Tale/02.mp3	Audio Tale/02.mp3	878778	480613	2026-12-26 12:00:10.669+00	72c1df44fa945bb17953d3eaa7d2231b	mp3	content	1	60	2026-12-26 11:59:27.171926+00	2026-12-26 12:00:10.679+00	\N	da117631-95b5-4353-a884-d8c494d4f1ac	f	\N	\N	\N
\.

COPY public.book_genres (book_id, genre_id) FROM stdin;
1	2
1	3
1	1
3	5
3	4
5	8
5	12
5	9
5	10
5	7
5	6
5	11
8	17
8	19
8	21
8	18
8	20
8	23
8	22
6	24
\.

COPY public.book_journal_entries (id, client_id, user_id, book_id, body, quote, chapter_title, position_percent, cfi, position_seconds, created_at, updated_at, deleted_at) FROM stdin;
2	f0dd47f3-155d-47ea-a8eb-fa4eef0ae5c0	2	6	Dear diary	\N	\N	\N	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	\N
\.

COPY public.book_metadata (book_id, title, subtitle, description, isbn10, isbn13, publisher, published_year, language, page_count, series_name, series_index, rating, cover_source, google_books_id, goodreads_id, amazon_id, hardcover_id, open_library_id, itunes_id, metadata_score, last_metadata_fetch_at, embedding, last_written_at, duration_seconds, abridged, audible_id, comicvine_id, chapters, locked_fields, updated_at, ranobedb_id, series_id, kobo_id, lubimyczytac_id, aladin_id, hardcover_edition_id, published_date, librofm_id, cover_updated_at, manifest_legacy_recorded, chapters_source, chapters_updated_at, chapters_updated_by, original_published_year, edition_name, series_unit, series_volume_index, published_date_precision, issue_end_date, issue_number_end, issue_label, issue_special, series_order_date, sort_title, sort_title_source, sort_title_rules_version) FROM stdin;
3	Metamorphosis	\N	\N	\N	\N	\N	2005	en	\N	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	56	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.6172134,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.46291006,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.15430336,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.6172134,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:10.042+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:10.042+00	\N	\N	\N	\N	\N	\N	2005-08-17	\N	2026-12-26 11:59:15.203+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Metamorphosis	auto	1
4	Audio Tale	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	25	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.6882472,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.6882472,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.22941573,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:10.684+00	120	f	\N	\N	\N	{}	2026-12-26 12:00:10.684+00	\N	\N	\N	\N	\N	\N	\N	\N	\N	t	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Audio Tale	auto	1
5	Pride and Prejudice	\N	\N	\N	\N	\N	1998	en	\N	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	56	\N	[0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.26211122,0,0,0.26211122,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0.0873704,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0.3494816,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:10.265+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:10.266+00	\N	\N	\N	\N	\N	\N	1998-06-01	\N	2026-12-26 11:59:27.558+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Pride and Prejudice	auto	1
2	Manual	\N	\N	\N	\N	\N	\N	\N	1	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	28	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:10.448+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:10.448+00	\N	\N	\N	\N	\N	\N	\N	\N	2026-12-26 11:59:03.21+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Manual	auto	1
1	The Adventures of Sherlock Holmes	\N	\N	\N	\N	\N	1999	en	\N	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	56	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3441236,0,0,0.3441236,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.114707865,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.45883146,0,0,0,0,0,0,0,0,0,0,0.3441236,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.45883146,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.45883146,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:09.959+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:09.959+00	\N	\N	\N	\N	\N	\N	1999-03-01	\N	2026-12-26 11:59:03.348+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Adventures of Sherlock Holmes, The	auto	1
7	Zine 01	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	25	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.70710677,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.70710677,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	\N	\N	f	\N	\N	\N	{}	2026-12-26 11:59:39.308+00	\N	\N	\N	\N	\N	\N	\N	\N	2026-12-26 11:59:39.295+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Zine 01	auto	1
8	A Christmas Carol in Prose; Being a Ghost Story of Christmas	\N	\N	\N	\N	\N	2004	en	\N	\N	\N	\N	extracted	\N	\N	\N	\N	\N	\N	56	\N	[0.073521465,0,0,0.29408586,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.22056438,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.29408586,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.29408586,0.29408586,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.29408586,0,0,0,0,0,0,0,0,0.22056438,0,0,0,0,0,0,0,0,0,0.22056438,0,0.29408586,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.22056438,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.29408586,0,0,0,0,0,0,0,0,0,0,0,0,0.44112876,0,0,0,0]	2026-12-26 12:00:10.387+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:10.388+00	\N	\N	\N	\N	\N	\N	2004-08-11	\N	2026-12-26 11:59:51.53+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Christmas Carol in Prose; Being a Ghost Story of Christmas, A	auto	1
6	Alice in Wonderland (my edit)	A curious tale	<p>Edited in BookOrbit</p>	\N	9780141439761	Macmillan	1865	en	192	Alice	1	5	extracted	\N	24213	\N	alices-adventures	\N	\N	89	\N	[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.09470274,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.3314596,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.37881097,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.28410822,0,0,0,0,0,0,0,0,0.3314596,0,0,0,0,0,0,0,0,0.18940549,0,0,0,0,0,0,0,0,0,0,0,0.28410822,0,0.28410822,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.09470274,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0.56821644,0.09470274,0,0,0,0,0,0,0,0.09470274,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]	2026-12-26 12:00:10.326+00	\N	f	\N	\N	\N	{}	2026-12-26 12:00:10.326+00	\N	1	\N	\N	\N	\N	1865-11-26	\N	2026-12-26 11:59:51.479+00	f	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	\N	f	\N	Alice in Wonderland (my edit)	auto	1
\.

COPY public.book_narrators (book_id, narrator_id, display_order) FROM stdin;
\.

COPY public.book_tags (book_id, tag_id) FROM stdin;
6	1
6	2
8	4
\.

COPY public.bookmarks (id, user_id, book_id, cfi, title, position_seconds, created_at, origin, device_pos, pageno, updated_at, deleted_at, client_id, note, chapter_id, book_file_id, page_index) FROM stdin;
1	1	6	epubcfi(/6/6!/4/2/8/7:68)	Rabbit hole	\N	2026-12-26 12:00:00.283349+00	web	\N	\N	2026-12-26 12:00:00.283349+00	\N	f4e55bdb-b3f8-4ab1-8661-3fa1cd2d8257	\N	\N	7	\N
\.

COPY public.books (id, library_id, library_folder_id, primary_file_id, folder_path, status, added_at, updated_at, primary_author_sort_name) FROM stdin;
2	2	2	1	/books/other/Manual	present	2026-12-26 11:58:51.015008+00	2026-12-26 11:59:03.275+00	\N
1	1	1	2	/books/fiction/Arthur Conan Doyle/Sherlock Holmes	present	2026-12-26 11:58:50.989552+00	2026-12-26 11:59:03.363+00	Doyle, Arthur Conan
3	1	1	3	/books/fiction/Franz Kafka/Metamorphosis	present	2026-12-26 11:59:03.05363+00	2026-12-26 11:59:15.22+00	Kafka, Franz
4	2	2	4	/books/other/Audio Tale	present	2026-12-26 11:59:03.122597+00	2026-12-26 11:59:27.453+00	Nora Vane
5	1	1	5	/books/fiction/Jane Austen/Pride and Prejudice	present	2026-12-26 11:59:15.101916+00	2026-12-26 11:59:27.573+00	Austen, Jane
7	2	2	8	/books/other/Zine	present	2026-12-26 11:59:27.243809+00	2026-12-26 11:59:39.31+00	\N
8	1	1	10	/books/fiction/Charles Dickens/A Christmas Carol	present	2026-12-26 11:59:51.277723+00	2026-12-26 11:59:51.547+00	Dickens, Charles
6	1	1	7	/books/fiction/Lewis Carroll/Alice	present	2026-12-26 11:59:27.179775+00	2026-12-26 11:59:58.924+00	Carroll, Lewis
\.

COPY public.collection_books (collection_id, book_id, added_at, "position") FROM stdin;
1	1	2026-12-26 12:00:00.381736+00	1
1	6	2026-12-26 12:00:00.381736+00	2
1	3	2026-12-26 12:00:00.381736+00	3
2	8	2026-12-26 12:00:00.40614+00	4
\.

COPY public.collections (id, user_id, name, icon, description, sync_to_kobo, display_order, created_at, updated_at, is_public, cover_aspect_ratio) FROM stdin;
1	1	jack favourites	star	\N	t	0	2026-12-26 12:00:00.139658+00	2026-12-26 12:00:00.139658+00	t	2/3
2	2	maria favourites	star	\N	t	0	2026-12-26 12:00:00.257132+00	2026-12-26 12:00:00.257132+00	f	2/3
\.

COPY public.email_recipients (id, user_id, name, email, is_default, device_type, preferred_format, default_template_id, created_at, updated_at, read_aloud_delivery) FROM stdin;
3	2	Kindle	maria@kindle.example	t	kindle	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	\N
4	2	Friend	friend@example.com	f	other	\N	\N	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	\N
\.

COPY public.genres (id, name) FROM stdin;
1	Detective and mystery stories, English
2	Holmes, Sherlock (Fictitious character) -- Fiction
3	Private investigators -- England -- Fiction
4	Metamorphosis -- Fiction
5	Psychological fiction
6	Courtship -- Fiction
7	Domestic fiction
8	England -- Fiction
9	Love stories
10	Sisters -- Fiction
11	Social classes -- Fiction
12	Young women -- Fiction
13	Alice (Fictitious character from Carroll) -- Juvenile fiction
14	Children's stories
15	Fantasy fiction
16	Imaginary places -- Juvenile fiction
17	Christmas stories
18	Ghost stories
19	London (England) -- Fiction
20	Misers -- Fiction
21	Poor families -- Fiction
22	Scrooge, Ebenezer (Fictitious character) -- Fiction
23	Sick children -- Fiction
24	Fantasy
\.

COPY public.koreader_users (id, user_id, username, password_hash, password_md5, sync_enabled, created_at, updated_at, read_aloud_delivery, hide_audio_only_books) FROM stdin;
2	2	maria-ko	x	5f4dcc3b5aa765d61d8327deb882cf99	t	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	\N	t
\.

COPY public.libraries (id, name, icon, display_order, cover_aspect_ratio, watch, auto_scan_cron_expression, metadata_precedence, format_priority, allowed_formats, organization_mode, exclude_patterns, reading_threshold, mark_as_finished_percent_complete, file_write_enabled, file_write_write_cover, file_write_epub_enabled, file_write_epub_max_file_size_mb, file_write_pdf_enabled, file_write_pdf_max_file_size_mb, file_write_cbx_enabled, file_write_cbx_max_file_size_mb, file_naming_pattern, metadata_fetch_preferences, book_metadata_fetch_config, book_metadata_fetch_last_run_at, book_metadata_fetch_last_queued_count, scan_mode, poll_interval_seconds, created_at, updated_at, file_rename_enabled, file_write_audio_enabled, file_write_audio_max_file_size_mb, file_write_kindle_enabled, file_write_kindle_max_file_size_mb, file_write_fb2_enabled, file_write_fb2_max_file_size_mb, added_at_source, koreader_hash_revision, file_write_all_files, file_write_read_along_enabled, file_write_read_along_max_file_size_mb, regex_metadata, read_only) FROM stdin;
1	Fiction	book	0	2/3	f	\N	["folderStructure", "embedded", "nfoFile", "opfFile", "sidecar", "regex"]	["epub", "kepub", "pdf", "cbz", "cbr", "cb7", "mobi", "azw3", "azw", "fb2", "djvu", "m4b", "mp3", "m4a", "opus", "ogg", "flac"]	[]	book_per_folder	[]	0.25	98	t	t	t	100	t	100	f	500	\N	\N	\N	\N	\N	auto	300	2026-12-26 11:58:50.95211+00	2026-12-26 12:00:09.835+00	f	t	500	f	100	f	100	imported	5	f	f	1000	\N	f
2	Other	book	0	2/3	f	\N	["folderStructure", "embedded", "nfoFile", "opfFile", "sidecar", "regex"]	["epub", "kepub", "pdf", "cbz", "cbr", "cb7", "mobi", "azw3", "azw", "fb2", "djvu", "m4b", "mp3", "m4a", "opus", "ogg", "flac"]	[]	book_per_folder	[]	0.25	98	t	t	t	100	t	100	f	500	\N	\N	\N	\N	\N	auto	300	2026-12-26 11:58:50.992265+00	2026-12-26 12:00:10.398+00	f	t	500	f	100	f	100	imported	3	f	f	1000	\N	f
\.

COPY public.notifications (id, user_id, type, title, message, action_url, meta, read, created_at, updated_at, group_key, count) FROM stdin;
1	1	scan_completed	Library scan completed	Added 3 books, updated 4, 0 missing	\N	{"jobId": 2, "libraryId": 2, "addedCount": 3, "triggeredBy": "watcher", "missingCount": 0, "updatedCount": 4}	f	2026-12-26 11:59:39.345454+00	2026-12-26 11:59:39.345454+00	scan_completed:library:2	1
2	1	achievement_unlocked	Achievement Unlocked!	Multi-Format	/statistics?tab=achievements	{"rarity": "rare", "iconName": "files", "achievementKey": "multi_format", "achievementName": "Multi-Format"}	f	2026-12-26 11:59:39.358477+00	2026-12-26 11:59:39.358477+00	\N	1
3	1	scan_completed	Library scan completed	Added 5 books, updated 6, 0 missing	\N	{"jobId": 1, "libraryId": 1, "addedCount": 5, "triggeredBy": "watcher", "missingCount": 0, "updatedCount": 6}	f	2026-12-26 11:59:51.580024+00	2026-12-26 11:59:51.580024+00	scan_completed:library:1	1
4	1	achievement_unlocked	Achievement Unlocked!	First Verdict	/statistics?tab=achievements	{"rarity": "common", "iconName": "gavel", "achievementKey": "first_verdict", "achievementName": "First Verdict"}	f	2026-12-26 11:59:58.98152+00	2026-12-26 11:59:58.98152+00	\N	1
5	1	achievement_unlocked	Achievement Unlocked!	Standing Ovation	/statistics?tab=achievements	{"rarity": "common", "iconName": "medal", "achievementKey": "standing_ovation", "achievementName": "Standing Ovation"}	f	2026-12-26 11:59:58.996255+00	2026-12-26 11:59:58.996255+00	\N	1
6	1	achievement_unlocked	Achievement Unlocked!	Bookmarked	/statistics?tab=achievements	{"rarity": "common", "iconName": "bookmark-check", "achievementKey": "bookmarked", "achievementName": "Bookmarked"}	f	2026-12-26 12:00:00.077059+00	2026-12-26 12:00:00.077059+00	\N	1
7	1	achievement_unlocked	Achievement Unlocked!	Ink Initiate	/statistics?tab=achievements	{"rarity": "common", "iconName": "book-open", "achievementKey": "books_finished_1", "achievementName": "Ink Initiate"}	f	2026-12-26 12:00:00.123171+00	2026-12-26 12:00:00.123171+00	\N	1
8	1	achievement_unlocked	Achievement Unlocked!	Genre Curious	/statistics?tab=achievements	{"rarity": "common", "iconName": "compass", "achievementKey": "genre_explorer_1", "achievementName": "Genre Curious"}	f	2026-12-26 12:00:00.130895+00	2026-12-26 12:00:00.130895+00	\N	1
9	2	achievement_unlocked	Achievement Unlocked!	Bookmarked	/statistics?tab=achievements	{"rarity": "common", "iconName": "bookmark-check", "achievementKey": "bookmarked", "achievementName": "Bookmarked"}	f	2026-12-26 12:00:00.209422+00	2026-12-26 12:00:00.209422+00	\N	1
10	2	achievement_unlocked	Achievement Unlocked!	Ink Initiate	/statistics?tab=achievements	{"rarity": "common", "iconName": "book-open", "achievementKey": "books_finished_1", "achievementName": "Ink Initiate"}	f	2026-12-26 12:00:00.242843+00	2026-12-26 12:00:00.242843+00	\N	1
11	2	achievement_unlocked	Achievement Unlocked!	First Verdict	/statistics?tab=achievements	{"rarity": "common", "iconName": "gavel", "achievementKey": "first_verdict", "achievementName": "First Verdict"}	f	2026-12-26 12:00:00.253205+00	2026-12-26 12:00:00.253205+00	\N	1
12	2	achievement_unlocked	Achievement Unlocked!	Genre Curious	/statistics?tab=achievements	{"rarity": "common", "iconName": "compass", "achievementKey": "genre_explorer_1", "achievementName": "Genre Curious"}	f	2026-12-26 12:00:00.254622+00	2026-12-26 12:00:00.254622+00	\N	1
13	1	achievement_unlocked	Achievement Unlocked!	It's Not You, It's Me	/statistics?tab=achievements	{"rarity": "common", "iconName": "book-x", "achievementKey": "dnf_self_aware", "achievementName": "It's Not You, It's Me"}	f	2026-12-26 12:00:00.329135+00	2026-12-26 12:00:00.329135+00	\N	1
14	1	file_write_back_completed	File metadata updated	Updated 15 fields	\N	{"bookId": 4, "fieldsWritten": ["title", "subtitle", "authors", "narrators", "publishedDate", "publishedYear", "publisher", "description", "genres", "language", "seriesName", "seriesIndex", "audibleId", "librofmId", "track"]}	f	2026-12-26 12:00:09.964096+00	2026-12-26 12:00:10.686+00	file_write_back_completed:user	7
\.

COPY public.reading_progress (book_file_id, user_id, percentage, cfi, page_number, position_seconds, updated_at, kobo_location_source, kobo_location_type, kobo_location_value, kobo_content_source_progress_percent, koreader_progress, last_read_at, media_overlay_fragment, media_overlay_section_index, narration_percentage, narration_updated_at, text_updated_at) FROM stdin;
7	1	12.5	epubcfi(/6/6!/4/2/8/7:68)	\N	\N	2026-12-26 11:59:59.995+00	\N	\N	\N	\N	\N	2026-12-26 11:59:59.996153+00	\N	\N	\N	\N	2026-12-26 11:59:59.995+00
7	2	12.5	epubcfi(/6/6!/4/2/8/7:68)	\N	\N	2026-12-26 12:00:00.158+00	\N	\N	\N	\N	\N	2026-12-26 12:00:00.159201+00	\N	\N	\N	\N	2026-12-26 12:00:00.158+00
1	2	50	\N	1	\N	2026-12-26 12:17:33.847178+00	\N	\N	\N	\N	\N	2026-12-26 12:17:33.847178+00	\N	\N	\N	\N	\N
8	2	33.5	\N	2	\N	2026-12-26 12:17:33.847178+00	\N	\N	\N	\N	\N	2026-12-26 12:17:33.847178+00	\N	\N	\N	\N	\N
\.

COPY public.reading_sessions (id, user_id, book_file_id, session_id, started_at, ended_at, duration_seconds, progress_delta, end_progress, source, book_id, attempt_id, source_device_key, session_type, sync_interval_started_at, file_format_snapshot, edited_at, original_started_at, original_ended_at, original_duration_seconds) FROM stdin;
\.

COPY public.smart_scopes (id, user_id, name, icon, filter, default_sort, is_public, display_order, created_at, updated_at, sync_to_kobo, cover_aspect_ratio) FROM stdin;
1	1	Dickens	star	{"join": "AND", "type": "group", "rules": [{"type": "rule", "field": "author", "value": ["Charles Dickens"], "operator": "includesAny"}]}	[]	f	0	2026-12-26 12:00:00.420297+00	2026-12-26 12:00:00.420297+00	f	2/3
4	2	Read fantasy	star	{"join": "AND", "type": "group", "rules": [{"type": "rule", "field": "readStatus", "value": ["read", "reading"], "operator": "includesAny"}, {"join": "OR", "type": "group", "rules": [{"type": "rule", "field": "genre", "value": ["Fantasy"], "operator": "includesAny"}, {"type": "rule", "field": "title", "value": "Al", "operator": "startsWith"}]}]}	[]	f	0	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	f	2/3
5	2	Long books	star	{"join": "AND", "type": "group", "rules": [{"type": "rule", "field": "genre", "value": ["Fantasy"], "operator": "includesAny"}, {"type": "rule", "field": "pageCount", "value": 500, "operator": "gt"}]}	[]	f	0	2026-12-26 12:17:33.847178+00	2026-12-26 12:17:33.847178+00	f	2/3
\.

COPY public.tags (id, name) FROM stdin;
1	favourite
2	kids
4	Horror, adult
\.

COPY public.user_book_notes (user_id, book_id, note, updated_at) FROM stdin;
1	6	Read to the kids	2026-12-26 12:00:00.344+00
\.

COPY public.user_book_ratings (user_id, book_id, rating, updated_at, rating_exact, cawpile_variant, cawpile_c, cawpile_a, cawpile_w, cawpile_p, cawpile_i, cawpile_l, cawpile_e) FROM stdin;
1	6	5	2026-12-26 11:59:58.939+00	\N	\N	\N	\N	\N	\N	\N	\N	\N
1	8	5	2026-12-26 12:00:00.099+00	4.5	\N	\N	\N	\N	\N	\N	\N	\N
2	8	5	2026-12-26 12:00:00.228+00	4.5	\N	\N	\N	\N	\N	\N	\N	\N
\.

COPY public.user_book_status (user_id, book_id, status, source, started_at, finished_at, updated_at) FROM stdin;
1	6	reading	auto	2026-12-26 00:00:00+00	\N	2026-12-26 12:00:00.033+00
1	8	read	manual	2026-11-01 00:00:00+00	2026-11-20 00:00:00+00	2026-12-26 12:00:00.079+00
2	6	reading	auto	2026-12-26 00:00:00+00	\N	2026-12-26 12:00:00.174+00
2	8	read	manual	2026-11-01 00:00:00+00	2026-11-20 00:00:00+00	2026-12-26 12:00:00.211+00
1	1	want_to_read	manual	\N	\N	2026-12-26 12:00:00.296+00
1	3	abandoned	manual	\N	\N	2026-12-26 12:00:00.318+00
1	5	on_hold	manual	2026-12-26 00:00:00+00	\N	2026-12-26 12:00:00.334+00
1	4	reading	auto	2026-12-26 00:00:00+00	\N	2026-12-26 12:00:00.451+00
\.

COPY public.user_content_filter_genres (user_id, filter_type, genre_id) FROM stdin;
2	include	24
\.

COPY public.user_content_filter_tags (user_id, filter_type, tag_id) FROM stdin;
2	exclude	4
\.

COPY public.user_library_access (user_id, library_id, access_level) FROM stdin;
2	1	viewer
\.

COPY public.user_permissions (user_id, permission_name) FROM stdin;
2	library_download
2	kobo_sync
2	koreader_sync
2	opds_access
\.

COPY public.users (id, username, name, email, password_hash, active, is_superuser, is_default_password, token_version, failed_login_attempts, locked_until, settings, oidc_subject, oidc_issuer, avatar_url, avatar_source, avatar_version, provisioning_method, created_at, updated_at, last_login_at, last_authenticated_at, reading_insights_sharing_level, reading_insights_consented_at, see_own_requested_books) FROM stdin;
2	maria	Maria	maria@example.com	$2b$12$xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx	t	f	f	2	0	\N	{}	\N	\N	\N	none	0	local	2026-12-26 11:59:59.321466+00	2026-12-26 11:59:59.652+00	2026-12-26 11:59:59.974+00	2026-12-26 11:59:59.974+00	private	\N	f
1	jackadmin	Jack Admin	admin@example.com	$2b$12$xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx	t	t	f	1	0	\N	{}	\N	\N	\N	none	0	local	2026-12-26 11:58:50.553161+00	2026-12-26 11:58:50.553161+00	2026-12-26 12:00:09.82+00	2026-12-26 12:00:09.82+00	private	\N	f
\.

--
-- PostgreSQL database dump complete
--
