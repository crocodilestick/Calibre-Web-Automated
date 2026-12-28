/*M!999999\- enable the sandbox mode */ 
-- MariaDB dump 10.19-11.4.14-MariaDB, for debian-linux-gnu (x86_64)
--
-- Host: localhost    Database: grimmory
-- ------------------------------------------------------
-- Server version	11.4.14-MariaDB-ubu2404

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*M!100616 SET @OLD_NOTE_VERBOSITY=@@NOTE_VERBOSITY, NOTE_VERBOSITY=0 */;

--
-- Table structure for table `annotations`
--

DROP TABLE IF EXISTS `annotations`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `annotations` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `cfi` varchar(1000) NOT NULL,
  `text` varchar(5000) NOT NULL,
  `color` varchar(20) DEFAULT NULL,
  `style` varchar(50) DEFAULT NULL,
  `note` varchar(5000) DEFAULT NULL,
  `chapter_title` varchar(500) DEFAULT NULL,
  `version` bigint(20) NOT NULL DEFAULT 0,
  `created_at` datetime NOT NULL,
  `updated_at` datetime NOT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `annotations`
--

LOCK TABLES `annotations` WRITE;
/*!40000 ALTER TABLE `annotations` DISABLE KEYS */;
INSERT INTO `annotations` VALUES
(1,2,2,'epubcfi(/6/6!/4/4,/1:0,/1:47)','Paragraph 1 of chapter 3 in The Glass Harbour.','#FACC15','highlight',NULL,'Chapter 3',0,'2026-12-26 11:54:55','2026-12-26 11:54:55'),
(2,2,2,'epubcfi(/6/6!/4/8,/1:0,/1:47)','Paragraph 3 of chapter 3 in The Glass Harbour.','#38BDF8','underline','Check this later','Chapter 3',0,'2026-12-26 11:54:55','2026-12-26 11:54:55');
/*!40000 ALTER TABLE `annotations` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `author`
--

DROP TABLE IF EXISTS `author`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `author` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) DEFAULT NULL,
  `description` text DEFAULT NULL,
  `asin` varchar(20) DEFAULT NULL,
  `name_locked` tinyint(1) NOT NULL DEFAULT 0,
  `description_locked` tinyint(1) NOT NULL DEFAULT 0,
  `asin_locked` tinyint(1) NOT NULL DEFAULT 0,
  `photo_locked` tinyint(1) NOT NULL DEFAULT 0,
  `sort_name` varchar(255) DEFAULT NULL,
  `sort_name_locked` tinyint(1) NOT NULL DEFAULT 0,
) ENGINE=InnoDB AUTO_INCREMENT=9 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `author`
--

LOCK TABLES `author` WRITE;
/*!40000 ALTER TABLE `author` DISABLE KEYS */;
INSERT INTO `author` VALUES
(1,'Dev Ruiz',NULL,NULL,0,0,0,0,'Ruiz, Dev',0),
(2,'Ada North',NULL,NULL,0,0,0,0,'North, Ada',0),
(3,'Ben Quill',NULL,NULL,0,0,0,0,'Quill, Ben',0),
(4,'Gil Hart',NULL,NULL,0,0,0,0,'Hart, Gil',0),
(5,'Unknown',NULL,NULL,0,0,0,0,'Unknown',0),
(6,'Cora Vale',NULL,NULL,0,0,0,0,'Vale, Cora',0),
(7,'Eli Moss',NULL,NULL,0,0,0,0,'Moss, Eli',0),
(8,'Hana Bell',NULL,NULL,0,0,0,0,'Bell, Hana',0);
/*!40000 ALTER TABLE `author` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book`
--

DROP TABLE IF EXISTS `book`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `library_id` bigint(20) NOT NULL,
  `library_path_id` bigint(20) DEFAULT NULL,
  `added_on` timestamp NULL DEFAULT current_timestamp(),
  `similar_books_json` text DEFAULT NULL,
  `metadata_match_score` float DEFAULT NULL,
  `read_status` varchar(20) DEFAULT 'UNREAD',
  `deleted` tinyint(1) DEFAULT 0,
  `deleted_at` timestamp NULL DEFAULT NULL,
  `metadata_updated_at` timestamp NULL DEFAULT NULL,
  `metadata_for_write_updated_at` timestamp NULL DEFAULT NULL,
  `book_cover_hash` varchar(20) DEFAULT NULL,
  `is_physical` tinyint(1) NOT NULL DEFAULT 0,
  `audiobook_cover_hash` varchar(20) DEFAULT NULL,
  `scanned_on` timestamp NULL DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=10 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book`
--

LOCK TABLES `book` WRITE;
/*!40000 ALTER TABLE `book` DISABLE KEYS */;
INSERT INTO `book` VALUES
(1,1,1,'2026-12-26 11:54:22',NULL,41.9355,'UNREAD',0,NULL,NULL,NULL,'BL-NLXO9X8YIZLB9',0,NULL,NULL),
(2,1,1,'2026-12-26 11:54:23',NULL,63.4409,'UNREAD',0,NULL,NULL,NULL,'BL-QSNMFN1949PNG',0,NULL,NULL),
(3,1,1,'2026-12-26 11:54:23',NULL,63.4409,'UNREAD',0,NULL,NULL,NULL,'BL-PQR99RLHD6KJN',0,NULL,NULL),
(4,1,1,'2026-12-26 11:54:24',NULL,23.6559,'UNREAD',0,NULL,NULL,NULL,NULL,0,NULL,NULL),
(5,1,1,'2026-12-26 11:54:24',NULL,23.6559,'UNREAD',0,NULL,NULL,NULL,NULL,0,NULL,NULL),
(6,1,1,'2026-12-26 11:54:24',NULL,67.7419,'UNREAD',0,NULL,'2026-12-26 11:54:54',NULL,'BL-4PE8DDAVM5UOG',0,NULL,NULL),
(7,1,1,'2026-12-26 11:54:24',NULL,41.9355,'UNREAD',0,NULL,NULL,NULL,'BL-HFD8GH97TR6ON',0,NULL,NULL),
(8,2,2,'2026-12-26 11:54:25',NULL,31.1828,'UNREAD',0,NULL,NULL,NULL,'BL-WWLBBP0HF1JZ8',0,NULL,NULL),
(9,2,2,'2026-12-26 11:54:25',NULL,31.1828,'UNREAD',0,NULL,NULL,NULL,'BL-YLYUI5JL7KYLA',0,NULL,NULL);
/*!40000 ALTER TABLE `book` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_file`
--

DROP TABLE IF EXISTS `book_file`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_file` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `book_id` bigint(20) NOT NULL,
  `file_name` varchar(1000) NOT NULL,
  `file_sub_path` varchar(512) NOT NULL,
  `file_size_kb` bigint(20) DEFAULT NULL,
  `initial_hash` varchar(128) DEFAULT NULL,
  `current_hash` varchar(128) DEFAULT NULL,
  `description` text DEFAULT NULL,
  `added_on` timestamp NULL DEFAULT current_timestamp(),
  `is_book` tinyint(1) DEFAULT 0,
  `book_type` varchar(32) DEFAULT NULL,
  `archive_type` varchar(255) DEFAULT NULL,
  `alt_format_current_hash` varchar(128) GENERATED ALWAYS AS (case when `is_book` = 1 then `current_hash` end) STORED,
  `is_folder_based` tinyint(1) NOT NULL DEFAULT 0,
  `duration_seconds` bigint(20) DEFAULT NULL,
  `bitrate` int(11) DEFAULT NULL,
  `sample_rate` int(11) DEFAULT NULL,
  `channels` int(11) DEFAULT NULL,
  `codec` varchar(50) DEFAULT NULL,
  `chapter_count` int(11) DEFAULT NULL,
  `chapters_json` text DEFAULT NULL,
  `is_fixed_layout` tinyint(1) NOT NULL DEFAULT 0,
) ENGINE=InnoDB AUTO_INCREMENT=11 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_file`
--

LOCK TABLES `book_file` WRITE;
/*!40000 ALTER TABLE `book_file` DISABLE KEYS */;
INSERT INTO `book_file` VALUES
(1,1,'Manual.pdf','Dev Ruiz/Manual',9,'e870f4888b2943762584aaf83b333bc3','e870f4888b2943762584aaf83b333bc3',NULL,'2026-12-26 11:54:22',1,'PDF',NULL,'e870f4888b2943762584aaf83b333bc3',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(2,2,'The Glass Harbour.epub','Ada North/The Glass Harbour',18,'c0892bb0f99364bb3bed2f0d8a3211f4','c0892bb0f99364bb3bed2f0d8a3211f4',NULL,'2026-12-26 11:54:23',1,'EPUB',NULL,'c0892bb0f99364bb3bed2f0d8a3211f4',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(3,3,'The Salt Bridge.epub','Ada North/The Salt Bridge',18,'0ed7f2f1b3e09458877dbcd577486d0b','0ed7f2f1b3e09458877dbcd577486d0b',NULL,'2026-12-26 11:54:23',1,'EPUB',NULL,'0ed7f2f1b3e09458877dbcd577486d0b',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(4,4,'Night Radio.m4b','Gil Hart/Night Radio',1037,'0ee789526206e3f199a781a1e925b794','0ee789526206e3f199a781a1e925b794',NULL,'2026-12-26 11:54:24',1,'AUDIOBOOK',NULL,'0ee789526206e3f199a781a1e925b794',0,120,69,44100,1,'AAC',1,'[{\"index\":0,\"title\":\"Full Audiobook\",\"startTimeMs\":0,\"endTimeMs\":120000,\"durationMs\":120000}]',0),
(5,5,'Folder Audio','Gil Hart',1407,'c922a1a5c051c7eb48381f723131835f','c922a1a5c051c7eb48381f723131835f',NULL,'2026-12-26 11:54:24',1,'AUDIOBOOK',NULL,'c922a1a5c051c7eb48381f723131835f',1,180,56,44100,1,'mp3',1,'[{\"index\":0,\"title\":\"Full Audiobook\",\"startTimeMs\":0,\"endTimeMs\":60029,\"durationMs\":60029}]',0),
(6,6,'scan0001.epub','Cora Vale/Bad Metadata',16,'3ab1f9c96b952cd1315865237bb4417e','3ab1f9c96b952cd1315865237bb4417e',NULL,'2026-12-26 11:54:24',1,'EPUB',NULL,'3ab1f9c96b952cd1315865237bb4417e',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(7,7,'Quiet Engines.pdf','Cora Vale/Quiet Engines',25,'c8afee74dace8aa53a74ed74512da134','c8afee74dace8aa53a74ed74512da134',NULL,'2026-12-26 11:54:24',1,'PDF',NULL,'c8afee74dace8aa53a74ed74512da134',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(8,7,'Quiet Engines.epub','Cora Vale/Quiet Engines',17,'4811457a200cd6bb82aa0753e51973d5','4811457a200cd6bb82aa0753e51973d5',NULL,'2026-12-26 11:54:25',1,'EPUB',NULL,'4811457a200cd6bb82aa0753e51973d5',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(9,8,'Star Post 002.cbz','Star Post',151,'12fdc32738a5f9191a991d0a546155c3','12fdc32738a5f9191a991d0a546155c3',NULL,'2026-12-26 11:54:25',1,'CBX','ZIP','12fdc32738a5f9191a991d0a546155c3',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0),
(10,9,'Star Post 001.cbz','Star Post',148,'2cf3d1382cd758096442aa73ae1bf64e','2cf3d1382cd758096442aa73ae1bf64e',NULL,'2026-12-26 11:54:25',1,'CBX','ZIP','2cf3d1382cd758096442aa73ae1bf64e',0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0);
/*!40000 ALTER TABLE `book_file` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_marks`
--

DROP TABLE IF EXISTS `book_marks`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_marks` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `cfi` varchar(1000) DEFAULT NULL,
  `title` varchar(255) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `color` varchar(7) DEFAULT NULL,
  `notes` varchar(2000) DEFAULT NULL,
  `priority` int(11) DEFAULT NULL,
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `version` bigint(20) NOT NULL DEFAULT 1,
  `position_ms` bigint(20) DEFAULT NULL,
  `track_index` int(11) DEFAULT NULL,
  `page_number` int(11) DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_marks`
--

LOCK TABLES `book_marks` WRITE;
/*!40000 ALTER TABLE `book_marks` DISABLE KEYS */;
INSERT INTO `book_marks` VALUES
(1,2,2,'epubcfi(/6/6!/4/12/1:0)','Where I was','2026-12-26 11:54:55',NULL,NULL,3,'2026-12-26 11:54:55',0,NULL,NULL,NULL),
(2,2,7,NULL,'PDF page','2026-12-26 11:54:55',NULL,NULL,3,'2026-12-26 11:54:55',0,NULL,NULL,12);
/*!40000 ALTER TABLE `book_marks` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_metadata`
--

DROP TABLE IF EXISTS `book_metadata`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_metadata` (
  `book_id` bigint(20) NOT NULL,
  `title` varchar(1000) DEFAULT NULL,
  `subtitle` varchar(1000) DEFAULT NULL,
  `publisher` varchar(1000) DEFAULT NULL,
  `published_date` date DEFAULT NULL,
  `description` text DEFAULT NULL,
  `isbn_13` varchar(64) DEFAULT NULL,
  `isbn_10` varchar(64) DEFAULT NULL,
  `page_count` int(11) DEFAULT NULL,
  `thumbnail` varchar(2000) DEFAULT NULL,
  `language` varchar(255) DEFAULT NULL,
  `rating` float DEFAULT NULL,
  `review_count` int(11) DEFAULT NULL,
  `cover` varchar(2000) DEFAULT NULL,
  `cover_updated_on` timestamp NULL DEFAULT NULL,
  `series_name` varchar(1000) DEFAULT NULL,
  `series_number` float DEFAULT NULL,
  `series_total` int(11) DEFAULT NULL,
  `all_fields_locked` tinyint(1) DEFAULT 0,
  `title_locked` tinyint(1) DEFAULT 0,
  `authors_locked` tinyint(1) DEFAULT 0,
  `categories_locked` tinyint(1) DEFAULT 0,
  `subtitle_locked` tinyint(1) DEFAULT 0,
  `publisher_locked` tinyint(1) DEFAULT 0,
  `published_date_locked` tinyint(1) DEFAULT 0,
  `description_locked` tinyint(1) DEFAULT 0,
  `isbn_13_locked` tinyint(1) DEFAULT 0,
  `isbn_10_locked` tinyint(1) DEFAULT 0,
  `page_count_locked` tinyint(1) DEFAULT 0,
  `thumbnail_locked` tinyint(1) DEFAULT 0,
  `language_locked` tinyint(1) DEFAULT 0,
  `cover_locked` tinyint(1) DEFAULT 0,
  `rating_locked` tinyint(1) DEFAULT 0,
  `review_count_locked` tinyint(1) DEFAULT 0,
  `series_name_locked` tinyint(1) DEFAULT 0,
  `series_number_locked` tinyint(1) DEFAULT 0,
  `series_total_locked` tinyint(1) DEFAULT 0,
  `amazon_rating` float DEFAULT NULL,
  `amazon_review_count` int(11) DEFAULT NULL,
  `goodreads_rating` float DEFAULT NULL,
  `goodreads_review_count` int(11) DEFAULT NULL,
  `amazon_rating_locked` tinyint(1) DEFAULT 0,
  `amazon_review_count_locked` tinyint(1) DEFAULT 0,
  `goodreads_rating_locked` tinyint(1) DEFAULT 0,
  `goodreads_review_count_locked` tinyint(1) DEFAULT 0,
  `asin` varchar(20) DEFAULT NULL,
  `asin_locked` tinyint(1) DEFAULT 0,
  `hardcover_rating` float DEFAULT NULL,
  `hardcover_review_count` int(11) DEFAULT NULL,
  `hardcover_rating_locked` tinyint(1) DEFAULT 0,
  `hardcover_review_count_locked` tinyint(1) DEFAULT 0,
  `goodreads_id` varchar(100) DEFAULT NULL,
  `hardcover_id` varchar(512) DEFAULT NULL,
  `google_id` varchar(100) DEFAULT NULL,
  `goodreads_id_locked` tinyint(1) DEFAULT 0,
  `hardcover_id_locked` tinyint(1) DEFAULT 0,
  `google_id_locked` tinyint(1) DEFAULT 0,
  `comicvine_id` varchar(100) DEFAULT NULL,
  `comicvine_id_locked` tinyint(1) DEFAULT 0,
  `reviews_locked` tinyint(1) DEFAULT 0,
  `moods_locked` tinyint(1) DEFAULT 0,
  `tags_locked` tinyint(1) DEFAULT 0,
  `embedding_vector` text DEFAULT NULL,
  `embedding_updated_at` datetime DEFAULT NULL,
  `search_text` text DEFAULT NULL,
  `hardcover_book_id` varchar(100) DEFAULT NULL,
  `hardcover_book_id_locked` tinyint(1) DEFAULT 0,
  `lubimyczytac_id` varchar(100) DEFAULT NULL,
  `lubimyczytac_rating` float DEFAULT NULL,
  `lubimyczytac_id_locked` tinyint(1) DEFAULT 0,
  `lubimyczytac_rating_locked` tinyint(1) DEFAULT 0,
  `ranobedb_id` varchar(100) DEFAULT NULL,
  `ranobedb_rating` float DEFAULT NULL,
  `ranobedb_id_locked` tinyint(1) DEFAULT 0,
  `ranobedb_rating_locked` tinyint(1) DEFAULT 0,
  `audiobook_cover_updated_on` timestamp NULL DEFAULT NULL,
  `audible_id` varchar(100) DEFAULT NULL,
  `audible_rating` float DEFAULT NULL,
  `audible_review_count` int(11) DEFAULT NULL,
  `audible_id_locked` tinyint(1) DEFAULT 0,
  `audible_rating_locked` tinyint(1) DEFAULT 0,
  `audible_review_count_locked` tinyint(1) DEFAULT 0,
  `audiobook_cover_locked` tinyint(1) DEFAULT 0,
  `narrator_locked` tinyint(1) DEFAULT 0,
  `abridged_locked` tinyint(1) DEFAULT 0,
  `narrator` varchar(500) DEFAULT NULL,
  `abridged` tinyint(1) DEFAULT NULL,
  `age_rating` int(11) DEFAULT NULL,
  `content_rating` varchar(20) DEFAULT NULL,
  `age_rating_locked` tinyint(1) NOT NULL DEFAULT 0,
  `content_rating_locked` tinyint(1) NOT NULL DEFAULT 0,
  `applebooks_id` varchar(100) DEFAULT NULL,
  `applebooks_rating` float DEFAULT NULL,
  `applebooks_review_count` int(11) DEFAULT NULL,
  `applebooks_id_locked` tinyint(1) DEFAULT 0,
  `applebooks_rating_locked` tinyint(1) DEFAULT 0,
  `applebooks_review_count_locked` tinyint(1) DEFAULT 0,
  `openlibrary_id` varchar(100) DEFAULT NULL,
  `openlibrary_id_locked` tinyint(1) DEFAULT 0,
  `douban_id` varchar(100) DEFAULT NULL,
  `douban_rating` float DEFAULT NULL,
  `douban_review_count` int(11) DEFAULT NULL,
  `douban_id_locked` tinyint(1) DEFAULT 0,
  `douban_rating_locked` tinyint(1) DEFAULT 0,
  `douban_review_count_locked` tinyint(1) DEFAULT 0,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_metadata`
--

LOCK TABLES `book_metadata` WRITE;
/*!40000 ALTER TABLE `book_metadata` DISABLE KEYS */;
INSERT INTO `book_metadata` VALUES
(1,'Lamp Manual',NULL,NULL,'2026-12-26','unspecified',NULL,NULL,20,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:23',NULL,NULL,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'lamp manual dev ruiz',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(2,'The Glass Harbour',NULL,'Test Press','2001-02-03','A test book.',NULL,NULL,NULL,NULL,'en',NULL,NULL,NULL,'2026-12-26 11:54:23','Harbour',1,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'the glass harbour harbour ada north ben quill',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(3,'The Salt Bridge',NULL,'Test Press','2001-02-03','A test book.',NULL,NULL,NULL,NULL,'en',NULL,NULL,NULL,'2026-12-26 11:54:24','Harbour',2.5,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'the salt bridge harbour ada north',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(4,'Night Radio',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'en',NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'night radio gil hart',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(5,'Folder Audio',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'en',NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'folder audio gil hart',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(6,'The Paper Orchard','A Case','Real House','2001-02-03','Fixed by hand.','9780306406157',NULL,NULL,NULL,'en',NULL,NULL,NULL,'2026-12-26 11:54:24','Orchard',1,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,'12345',NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'the paper orchard a case orchard hana bell',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,16,'TEEN',0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(7,'Quiet Engines',NULL,NULL,'2026-12-26','unspecified',NULL,NULL,40,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:25',NULL,NULL,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'quiet engines cora vale',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(8,'Issue 2',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:25','Star Post',2,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'issue 2 star post eli moss',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0),
(9,'Issue 1',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:25','Star Post',1,NULL,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,0,0,NULL,0,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,0,0,0,NULL,NULL,'issue 1 star post eli moss',NULL,0,NULL,NULL,0,0,NULL,NULL,0,0,NULL,NULL,NULL,NULL,0,0,0,0,0,0,NULL,NULL,NULL,NULL,0,0,NULL,NULL,NULL,0,0,0,NULL,0,NULL,NULL,NULL,0,0,0);
/*!40000 ALTER TABLE `book_metadata` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_metadata_author_mapping`
--

DROP TABLE IF EXISTS `book_metadata_author_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_metadata_author_mapping` (
  `book_id` bigint(20) NOT NULL,
  `author_id` bigint(20) NOT NULL,
  `sort_order` int(11) NOT NULL DEFAULT 0,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_metadata_author_mapping`
--

LOCK TABLES `book_metadata_author_mapping` WRITE;
/*!40000 ALTER TABLE `book_metadata_author_mapping` DISABLE KEYS */;
INSERT INTO `book_metadata_author_mapping` VALUES
(1,1,0),
(2,2,0),
(3,2,0),
(2,3,1),
(4,4,0),
(5,4,0),
(7,6,0),
(8,7,0),
(9,7,0),
(6,8,0);
/*!40000 ALTER TABLE `book_metadata_author_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_metadata_category_mapping`
--

DROP TABLE IF EXISTS `book_metadata_category_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_metadata_category_mapping` (
  `book_id` bigint(20) NOT NULL,
  `category_id` bigint(20) NOT NULL,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_metadata_category_mapping`
--

LOCK TABLES `book_metadata_category_mapping` WRITE;
/*!40000 ALTER TABLE `book_metadata_category_mapping` DISABLE KEYS */;
INSERT INTO `book_metadata_category_mapping` VALUES
(2,1),
(3,1),
(2,2),
(6,3);
/*!40000 ALTER TABLE `book_metadata_category_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_metadata_mood_mapping`
--

DROP TABLE IF EXISTS `book_metadata_mood_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_metadata_mood_mapping` (
  `book_id` bigint(20) NOT NULL,
  `mood_id` bigint(20) NOT NULL,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_metadata_mood_mapping`
--

LOCK TABLES `book_metadata_mood_mapping` WRITE;
/*!40000 ALTER TABLE `book_metadata_mood_mapping` DISABLE KEYS */;
INSERT INTO `book_metadata_mood_mapping` VALUES
(6,1);
/*!40000 ALTER TABLE `book_metadata_mood_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_metadata_tag_mapping`
--

DROP TABLE IF EXISTS `book_metadata_tag_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_metadata_tag_mapping` (
  `book_id` bigint(20) NOT NULL,
  `tag_id` bigint(20) NOT NULL,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_metadata_tag_mapping`
--

LOCK TABLES `book_metadata_tag_mapping` WRITE;
/*!40000 ALTER TABLE `book_metadata_tag_mapping` DISABLE KEYS */;
INSERT INTO `book_metadata_tag_mapping` VALUES
(6,1);
/*!40000 ALTER TABLE `book_metadata_tag_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_notes`
--

DROP TABLE IF EXISTS `book_notes`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_notes` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `title` varchar(255) DEFAULT NULL,
  `content` text NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_notes`
--

LOCK TABLES `book_notes` WRITE;
/*!40000 ALTER TABLE `book_notes` DISABLE KEYS */;
INSERT INTO `book_notes` VALUES
(1,2,3,'Thoughts','Loved the ending.','2026-12-26 11:54:55','2026-12-26 11:54:55');
/*!40000 ALTER TABLE `book_notes` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_notes_v2`
--

DROP TABLE IF EXISTS `book_notes_v2`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_notes_v2` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `cfi` varchar(1000) NOT NULL,
  `selected_text` varchar(5000) DEFAULT NULL,
  `note_content` text NOT NULL,
  `color` varchar(20) DEFAULT NULL,
  `chapter_title` varchar(500) DEFAULT NULL,
  `version` bigint(20) NOT NULL DEFAULT 0,
  `created_at` datetime NOT NULL,
  `updated_at` datetime NOT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_notes_v2`
--

LOCK TABLES `book_notes_v2` WRITE;
/*!40000 ALTER TABLE `book_notes_v2` DISABLE KEYS */;
INSERT INTO `book_notes_v2` VALUES
(1,2,2,'epubcfi(/6/8!/4/4,/1:0,/1:11)','Paragraph 1','A reader note','#4ADE80','Chapter 4',0,'2026-12-26 11:54:55','2026-12-26 11:54:55');
/*!40000 ALTER TABLE `book_notes_v2` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `book_shelf_mapping`
--

DROP TABLE IF EXISTS `book_shelf_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `book_shelf_mapping` (
  `book_id` bigint(20) NOT NULL,
  `shelf_id` bigint(20) NOT NULL,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `book_shelf_mapping`
--

LOCK TABLES `book_shelf_mapping` WRITE;
/*!40000 ALTER TABLE `book_shelf_mapping` DISABLE KEYS */;
INSERT INTO `book_shelf_mapping` VALUES
(2,4),
(3,4),
(7,4),
(3,5),
(9,5);
/*!40000 ALTER TABLE `book_shelf_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `category`
--

DROP TABLE IF EXISTS `category`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `category` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `category`
--

LOCK TABLES `category` WRITE;
/*!40000 ALTER TABLE `category` DISABLE KEYS */;
INSERT INTO `category` VALUES
(1,'Fantasy'),
(3,'Mystery'),
(2,'Sea');
/*!40000 ALTER TABLE `category` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `email_recipient_v2`
--

DROP TABLE IF EXISTS `email_recipient_v2`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `email_recipient_v2` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `email` varchar(255) NOT NULL,
  `name` varchar(255) NOT NULL,
  `is_default` tinyint(1) NOT NULL DEFAULT 0,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `email_recipient_v2`
--

LOCK TABLES `email_recipient_v2` WRITE;
/*!40000 ALTER TABLE `email_recipient_v2` DISABLE KEYS */;
INSERT INTO `email_recipient_v2` VALUES
(1,2,'mia@kindle.com','Kindle',1,'2026-12-26 11:54:56');
/*!40000 ALTER TABLE `email_recipient_v2` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `koreader_user`
--

DROP TABLE IF EXISTS `koreader_user`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `koreader_user` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `username` varchar(100) NOT NULL,
  `password` varchar(255) NOT NULL,
  `password_md5` varchar(255) NOT NULL,
  `sync_enabled` tinyint(1) DEFAULT NULL,
  `booklore_user_id` bigint(20) DEFAULT NULL,
  `created_at` timestamp NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `koreader_user`
--

LOCK TABLES `koreader_user` WRITE;
/*!40000 ALTER TABLE `koreader_user` DISABLE KEYS */;
INSERT INTO `koreader_user` VALUES
(1,'mia-ko','kosecret','dd77640ece9b197b3b4de640038097ce',1,2,'2026-12-26 11:54:55','2026-12-26 11:54:56');
/*!40000 ALTER TABLE `koreader_user` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `library`
--

DROP TABLE IF EXISTS `library`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `library` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
  `sort` varchar(255) DEFAULT NULL,
  `icon` varchar(64) DEFAULT NULL,
  `watch` tinyint(1) NOT NULL DEFAULT 0,
  `file_naming_pattern` varchar(1000) DEFAULT NULL,
  `icon_type` varchar(255) DEFAULT NULL,
  `format_priority` text DEFAULT NULL,
  `organization_mode` varchar(50) DEFAULT 'BOOK_PER_FILE',
  `allowed_formats` text DEFAULT NULL,
  `metadata_source` varchar(20) DEFAULT 'EMBEDDED',
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `library`
--

LOCK TABLES `library` WRITE;
/*!40000 ALTER TABLE `library` DISABLE KEYS */;
INSERT INTO `library` VALUES
(1,'Books',NULL,'book',0,NULL,'LUCIDE',NULL,'AUTO_DETECT',NULL,'EMBEDDED'),
(2,'Comics',NULL,'book',0,NULL,'LUCIDE',NULL,'AUTO_DETECT',NULL,'EMBEDDED');
/*!40000 ALTER TABLE `library` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `library_path`
--

DROP TABLE IF EXISTS `library_path`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `library_path` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `path` text DEFAULT NULL,
  `library_id` bigint(20) DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `library_path`
--

LOCK TABLES `library_path` WRITE;
/*!40000 ALTER TABLE `library_path` DISABLE KEYS */;
INSERT INTO `library_path` VALUES
(1,'/books',1),
(2,'/comics',2);
/*!40000 ALTER TABLE `library_path` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `magic_shelf`
--

DROP TABLE IF EXISTS `magic_shelf`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `magic_shelf` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `name` varchar(255) NOT NULL,
  `icon` varchar(64) DEFAULT NULL,
  `filter_json` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL CHECK (json_valid(`filter_json`)),
  `created_at` timestamp NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `is_public` tinyint(1) NOT NULL DEFAULT 0,
  `icon_type` varchar(255) DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `magic_shelf`
--

LOCK TABLES `magic_shelf` WRITE;
/*!40000 ALTER TABLE `magic_shelf` DISABLE KEYS */;
INSERT INTO `magic_shelf` VALUES
(1,2,'Finished fantasy','wand','{\"name\": \"g\", \"type\": \"group\", \"join\": \"and\", \"rules\": [{\"type\": \"rule\", \"field\": \"categories\", \"operator\": \"includes_any\", \"value\": [\"Fantasy\"]}, {\"type\": \"rule\", \"field\": \"readStatus\", \"operator\": \"equals\", \"value\": \"READ\"}]}','2026-12-26 11:54:55','2026-12-26 11:54:55',0,'LUCIDE');
/*!40000 ALTER TABLE `magic_shelf` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `mood`
--

DROP TABLE IF EXISTS `mood`;
CREATE TABLE `mood` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`),
  KEY `idx_mood_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

LOCK TABLES `mood` WRITE;
INSERT INTO `mood` VALUES
(1,'Wistful');
UNLOCK TABLES;

--
-- Table structure for table `opds_user_v2`
--

DROP TABLE IF EXISTS `opds_user_v2`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `opds_user_v2` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `username` varchar(100) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `created_at` timestamp NULL DEFAULT current_timestamp(),
  `updated_at` timestamp NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
  `sort_order` varchar(20) NOT NULL DEFAULT 'RECENT',
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `opds_user_v2`
--

LOCK TABLES `opds_user_v2` WRITE;
/*!40000 ALTER TABLE `opds_user_v2` DISABLE KEYS */;
INSERT INTO `opds_user_v2` VALUES
(1,2,'mia-opds','$2a$10$Yf2CJ1BDnH54TfIbQlNO/ubHHUF8QIbj5Q8XcPhqbRGXuLjVqks9S','2026-12-26 11:54:56','2026-12-26 11:54:56','RECENT');
/*!40000 ALTER TABLE `opds_user_v2` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `pdf_annotations`
--

DROP TABLE IF EXISTS `pdf_annotations`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `pdf_annotations` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `data` longtext NOT NULL,
  `version` bigint(20) NOT NULL DEFAULT 0,
  `created_at` datetime NOT NULL,
  `updated_at` datetime NOT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `pdf_annotations`
--

LOCK TABLES `pdf_annotations` WRITE;
/*!40000 ALTER TABLE `pdf_annotations` DISABLE KEYS */;
INSERT INTO `pdf_annotations` VALUES
(1,2,7,'[{\"annotationType\": 9, \"pageIndex\": 3, \"color\": [255, 255, 0], \"rect\": [72, 700, 300, 715]}]',0,'2026-12-26 11:54:55','2026-12-26 11:54:55');
/*!40000 ALTER TABLE `pdf_annotations` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `reading_sessions`
--

DROP TABLE IF EXISTS `reading_sessions`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `reading_sessions` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `book_type` varchar(10) NOT NULL,
  `start_time` datetime NOT NULL,
  `end_time` datetime NOT NULL,
  `duration_seconds` int(11) NOT NULL,
  `start_progress` float DEFAULT NULL,
  `end_progress` float DEFAULT NULL,
  `progress_delta` float DEFAULT NULL,
  `start_location` varchar(500) DEFAULT NULL,
  `end_location` varchar(500) DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT current_timestamp(),
  `duration_formatted` varchar(50) DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `reading_sessions`
--

LOCK TABLES `reading_sessions` WRITE;
/*!40000 ALTER TABLE `reading_sessions` DISABLE KEYS */;
INSERT INTO `reading_sessions` VALUES
(1,2,2,'EPUB','2026-12-20 20:00:00','2026-12-20 20:30:00',1800,20,41.5,21.5,'a','b','2026-12-26 11:54:55','30m');
/*!40000 ALTER TABLE `reading_sessions` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `shelf`
--

DROP TABLE IF EXISTS `shelf`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `shelf` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `name` varchar(255) NOT NULL,
  `sort` varchar(255) DEFAULT NULL,
  `icon` varchar(64) DEFAULT NULL,
  `icon_type` varchar(255) DEFAULT NULL,
  `is_public` tinyint(1) NOT NULL DEFAULT 0,
) ENGINE=InnoDB AUTO_INCREMENT=6 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `shelf`
--

LOCK TABLES `shelf` WRITE;
/*!40000 ALTER TABLE `shelf` DISABLE KEYS */;
INSERT INTO `shelf` VALUES
(1,1,'Favorites',NULL,'heart','LUCIDE',0),
(2,2,'Favorites',NULL,'heart','LUCIDE',0),
(3,3,'Favorites',NULL,'heart','LUCIDE',0),
(4,2,'Beach reads',NULL,'book','LUCIDE',0),
(5,1,'House picks',NULL,'star','LUCIDE',1);
/*!40000 ALTER TABLE `shelf` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `tag`
--

DROP TABLE IF EXISTS `tag`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `tag` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `tag`
--

LOCK TABLES `tag` WRITE;
/*!40000 ALTER TABLE `tag` DISABLE KEYS */;
INSERT INTO `tag` VALUES
(1,'cosy');
/*!40000 ALTER TABLE `tag` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `user_book_file_progress`
--

DROP TABLE IF EXISTS `user_book_file_progress`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_book_file_progress` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_file_id` bigint(20) NOT NULL,
  `position_data` varchar(1000) DEFAULT NULL,
  `position_href` varchar(1000) DEFAULT NULL,
  `progress_percent` float DEFAULT NULL,
  `last_read_time` timestamp NULL DEFAULT NULL,
  `tts_position_cfi` varchar(1000) DEFAULT NULL,
  `content_source_progress_percent` float DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=6 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `user_book_file_progress`
--

LOCK TABLES `user_book_file_progress` WRITE;
/*!40000 ALTER TABLE `user_book_file_progress` DISABLE KEYS */;
INSERT INTO `user_book_file_progress` VALUES
(1,2,2,'epubcfi(/6/6!/4/22:0)','c3.xhtml',45,'2026-12-26 11:54:56',NULL,NULL),
(2,2,7,'12',NULL,30,'2026-12-26 11:54:54',NULL,NULL),
(3,2,10,'5',NULL,41,'2026-12-26 11:54:54',NULL,NULL),
(4,2,4,'45000',NULL,37.5,'2026-12-26 11:54:54',NULL,NULL),
(5,3,2,'epubcfi(/6/4!/4/6/1:0)','c2.xhtml',20,'2026-12-26 11:54:54',NULL,NULL);
/*!40000 ALTER TABLE `user_book_file_progress` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `user_book_progress`
--

DROP TABLE IF EXISTS `user_book_progress`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_book_progress` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `book_id` bigint(20) NOT NULL,
  `last_read_time` timestamp NULL DEFAULT NULL,
  `pdf_progress` int(11) DEFAULT NULL,
  `epub_progress` varchar(1000) DEFAULT NULL,
  `pdf_progress_percent` float DEFAULT NULL,
  `epub_progress_percent` float DEFAULT NULL,
  `cbx_progress` int(11) DEFAULT NULL,
  `cbx_progress_percent` float DEFAULT NULL,
  `read_status` varchar(20) DEFAULT NULL,
  `date_finished` timestamp NULL DEFAULT NULL,
  `koreader_progress` varchar(1000) DEFAULT NULL,
  `koreader_progress_percent` float DEFAULT NULL,
  `koreader_device` varchar(100) DEFAULT NULL,
  `koreader_device_id` varchar(100) DEFAULT NULL,
  `koreader_last_sync_time` timestamp NULL DEFAULT NULL,
  `kobo_progress_percent` float DEFAULT NULL,
  `kobo_location` varchar(1000) DEFAULT NULL,
  `kobo_location_type` varchar(50) DEFAULT NULL,
  `kobo_location_source` varchar(512) DEFAULT NULL,
  `kobo_progress_received_time` timestamp NULL DEFAULT NULL,
  `kobo_status_sent_time` timestamp NULL DEFAULT NULL,
  `read_status_modified_time` timestamp NULL DEFAULT NULL,
  `kobo_progress_sent_time` timestamp NULL DEFAULT NULL,
  `personal_rating` tinyint(4) DEFAULT NULL,
  `epub_progress_href` varchar(1000) DEFAULT NULL,
) ENGINE=InnoDB AUTO_INCREMENT=10 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `user_book_progress`
--

LOCK TABLES `user_book_progress` WRITE;
/*!40000 ALTER TABLE `user_book_progress` DISABLE KEYS */;
INSERT INTO `user_book_progress` VALUES
(1,2,2,'2026-12-26 11:54:56',NULL,'epubcfi(/6/6!/4/22:0)',NULL,45,NULL,NULL,'READING',NULL,'/body/DocFragment[3]/body/p[10]/text().0',0.45,'Kobo','K1','2026-12-26 11:54:56',NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,NULL,'c3.xhtml'),
(2,2,3,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'READ','2026-12-26 11:54:54',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,9,NULL),
(3,2,6,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'PAUSED',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,NULL,NULL),
(4,2,8,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'ABANDONED',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,NULL,NULL),
(5,2,9,'2026-12-26 11:54:54',NULL,NULL,NULL,NULL,5,41,'READING',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,NULL,NULL),
(6,2,1,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'WONT_READ',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,NULL,NULL),
(7,3,2,'2026-12-26 11:54:54',NULL,'epubcfi(/6/4!/4/6/1:0)',NULL,20,NULL,NULL,'READING',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-26 11:54:54',NULL,6,'c2.xhtml'),
(8,2,7,'2026-12-26 11:54:54',12,NULL,30,NULL,NULL,NULL,'READING',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL),
(9,2,4,'2026-12-26 11:54:54',NULL,NULL,NULL,NULL,NULL,NULL,'READING',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
/*!40000 ALTER TABLE `user_book_progress` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `user_content_restriction`
--

DROP TABLE IF EXISTS `user_content_restriction`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_content_restriction` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `restriction_type` varchar(20) NOT NULL,
  `mode` varchar(15) NOT NULL,
  `value` varchar(255) NOT NULL,
  `created_at` timestamp NULL DEFAULT current_timestamp(),
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `user_content_restriction`
--

LOCK TABLES `user_content_restriction` WRITE;
/*!40000 ALTER TABLE `user_content_restriction` DISABLE KEYS */;
INSERT INTO `user_content_restriction` VALUES
(1,3,'CATEGORY','EXCLUDE','Science Fiction','2026-12-26 11:54:35');
/*!40000 ALTER TABLE `user_content_restriction` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `user_library_mapping`
--

DROP TABLE IF EXISTS `user_library_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_library_mapping` (
  `user_id` bigint(20) NOT NULL,
  `library_id` bigint(20) NOT NULL,
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `user_library_mapping`
--

LOCK TABLES `user_library_mapping` WRITE;
/*!40000 ALTER TABLE `user_library_mapping` DISABLE KEYS */;
INSERT INTO `user_library_mapping` VALUES
(2,1),
(3,1),
(2,2);
/*!40000 ALTER TABLE `user_library_mapping` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `user_permissions`
--

DROP TABLE IF EXISTS `user_permissions`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_permissions` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `permission_upload` tinyint(1) NOT NULL DEFAULT 0,
  `permission_download` tinyint(1) NOT NULL DEFAULT 0,
  `permission_edit_metadata` tinyint(1) NOT NULL DEFAULT 0,
  `permission_manipulate_library` tinyint(1) NOT NULL DEFAULT 0,
  `permission_admin` tinyint(1) NOT NULL DEFAULT 0,
  `permission_email_book` tinyint(1) NOT NULL DEFAULT 1,
  `permission_delete_book` tinyint(1) NOT NULL DEFAULT 0,
  `permission_sync_koreader` tinyint(1) NOT NULL DEFAULT 0,
  `permission_sync_kobo` tinyint(1) NOT NULL DEFAULT 0,
  `permission_access_opds` tinyint(1) NOT NULL DEFAULT 0,
  `permission_manage_metadata_config` tinyint(1) NOT NULL DEFAULT 0,
  `permission_access_bookdrop` tinyint(1) NOT NULL DEFAULT 0,
  `permission_access_library_stats` tinyint(1) NOT NULL DEFAULT 0,
  `permission_access_user_stats` tinyint(1) NOT NULL DEFAULT 0,
  `permission_access_task_manager` tinyint(1) NOT NULL DEFAULT 0,
  `permission_manage_global_preferences` tinyint(1) NOT NULL DEFAULT 0,
  `permission_manage_icons` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_auto_fetch_metadata` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_custom_fetch_metadata` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_edit_metadata` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_regenerate_cover` tinyint(1) NOT NULL DEFAULT 0,
  `permission_move_organize_files` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_lock_unlock_metadata` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_reset_booklore_read_progress` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_reset_koreader_read_progress` tinyint(1) NOT NULL DEFAULT 0,
  `permission_bulk_reset_book_read_status` tinyint(1) NOT NULL DEFAULT 0,
  `permission_manage_fonts` tinyint(1) NOT NULL DEFAULT 0,
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `user_permissions`
--

LOCK TABLES `user_permissions` WRITE;
/*!40000 ALTER TABLE `user_permissions` DISABLE KEYS */;
INSERT INTO `user_permissions` VALUES
(1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1),
(2,2,1,1,1,0,0,1,0,1,1,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0),
(3,3,0,1,0,0,0,1,0,1,1,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0);
/*!40000 ALTER TABLE `user_permissions` ENABLE KEYS */;
UNLOCK TABLES;

--
-- Table structure for table `users`
--

DROP TABLE IF EXISTS `users`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `users` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `username` varchar(255) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `is_default_password` tinyint(1) NOT NULL DEFAULT 1,
  `name` varchar(255) NOT NULL,
  `email` varchar(255) DEFAULT NULL,
  `book_preferences` text DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  `provisioning_method` varchar(50) DEFAULT NULL,
  `oidc_subject` varchar(255) DEFAULT NULL,
  `oidc_issuer` varchar(512) DEFAULT NULL,
  `avatar_url` varchar(1024) DEFAULT NULL,
  `locale` varchar(16) NOT NULL DEFAULT 'en',
  `theme` varchar(32) NOT NULL DEFAULT 'grimmory',
  `theme_accent` varchar(32) DEFAULT NULL,
  `theme_sync_enabled` tinyint(1) NOT NULL DEFAULT 1,
  `ui_font` varchar(32) NOT NULL DEFAULT 'default',
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Dumping data for table `users`
--

LOCK TABLES `users` WRITE;
/*!40000 ALTER TABLE `users` DISABLE KEYS */;
INSERT INTO `users` VALUES
(1,'admin','$2a$10$XQbpr0vgatm.xBiJO/lvluP3ms2e5sE1RuChKfGr7N8MjFuxa21VO',0,'Admin','admin@example.org',NULL,'2026-12-26 11:53:06','LOCAL',NULL,NULL,NULL,'en','grimmory',NULL,1,'default'),
(2,'mia','$2a$10$qI75Df4uiXnbzf/0bUdB4Ozi34OE3L4FQ/5E/n/LMw4xggFaR4uG.',1,'Mia Reader','mia@example.org',NULL,'2026-12-26 11:54:34','LOCAL',NULL,NULL,NULL,'en','grimmory',NULL,1,'default'),
(3,'leo','$2a$10$RlUWEhsYcNL/fbYmbtuUSePBvTnWZIl7fB1xowpKLkIR6ZJslRI9G',1,'Leo Kid','leo@example.org',NULL,'2026-12-26 11:54:35','LOCAL',NULL,NULL,NULL,'en','grimmory',NULL,1,'default');
/*!40000 ALTER TABLE `users` ENABLE KEYS */;
UNLOCK TABLES;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*M!100616 SET NOTE_VERBOSITY=@OLD_NOTE_VERBOSITY */;

-- Dump completed on 2026-12-26 12:00:09
