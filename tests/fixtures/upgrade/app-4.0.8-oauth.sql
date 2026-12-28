-- app.db as v4.0.8 wrote it (its own code: configuration saved, then a sign-in that made the
-- account "alice"). OAuth with GitHub, Google and OpenID Connect; every key in here is made up.
-- @LIBRARY@ and @PORT@ are filled in by tests/api/test_oauth_upgrade.py.
BEGIN TRANSACTION;
CREATE TABLE archived_book (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	book_id INTEGER, 
	is_archived BOOLEAN, 
	last_modified DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE book_read_link (
	id INTEGER NOT NULL, 
	book_id INTEGER, 
	user_id INTEGER, 
	read_status INTEGER NOT NULL, 
	last_modified DATETIME, 
	last_time_started_reading DATETIME, 
	times_started_reading INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE book_shelf_link (
	id INTEGER NOT NULL, 
	book_id INTEGER, 
	"order" INTEGER, 
	shelf INTEGER, 
	date_added DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(shelf) REFERENCES shelf (id)
);
CREATE TABLE bookmark (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	book_id INTEGER, 
	format VARCHAR COLLATE "NOCASE", 
	bookmark_key VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE dismissed_duplicate_groups (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	group_hash VARCHAR(32) NOT NULL, 
	dismissed_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT unique_user_duplicate_dismissed UNIQUE (user_id, group_hash), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE downloads (
	id INTEGER NOT NULL, 
	book_id INTEGER, 
	user_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE flask_dance_oauth (
	provider_user_id VARCHAR(256), 
	user_id INTEGER, 
	id INTEGER NOT NULL, 
	provider VARCHAR(50) NOT NULL, 
	created_at DATETIME NOT NULL, 
	token JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
INSERT INTO "flask_dance_oauth" VALUES('p-1',3,1,'3','2026-12-24 18:01:49.390208','{"access_token": "t", "token_type": "Bearer", "expires_in": 3600, "expires_at": 1798138909}');
CREATE TABLE flask_settings (
	id INTEGER NOT NULL, 
	flask_session_key BLOB, 
	PRIMARY KEY (id)
);
INSERT INTO "flask_settings" VALUES(1,X'38EF42AF41C1C68E739F8B4A9A76E58B73FF9A3A48EA72D8CBA82E975380663B');
CREATE TABLE hardcover_book_blacklist (
	id INTEGER NOT NULL, 
	book_id INTEGER NOT NULL, 
	blacklist_annotations BOOLEAN, 
	blacklist_reading_progress BOOLEAN, 
	PRIMARY KEY (id), 
	UNIQUE (book_id)
);
CREATE TABLE hardcover_match_queue (
	id INTEGER NOT NULL, 
	book_id INTEGER NOT NULL, 
	book_title VARCHAR NOT NULL, 
	book_authors VARCHAR NOT NULL, 
	search_query VARCHAR NOT NULL, 
	hardcover_results VARCHAR NOT NULL, 
	confidence_scores VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	reviewed INTEGER NOT NULL, 
	selected_result_id VARCHAR, 
	review_action VARCHAR, 
	reviewed_at VARCHAR, 
	reviewed_by VARCHAR, 
	PRIMARY KEY (id)
);
CREATE TABLE hidden_magic_shelf_templates (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	template_key VARCHAR, 
	shelf_id INTEGER, 
	hidden_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT unique_user_template_hidden UNIQUE (user_id, template_key), 
	CONSTRAINT unique_user_shelf_hidden UNIQUE (user_id, shelf_id), 
	FOREIGN KEY(user_id) REFERENCES user (id), 
	FOREIGN KEY(shelf_id) REFERENCES magic_shelf (id)
);
CREATE TABLE kobo_annotation_sync (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	annotation_id VARCHAR NOT NULL, 
	book_id INTEGER NOT NULL, 
	synced_to_hardcover BOOLEAN, 
	hardcover_journal_id INTEGER, 
	created_at DATETIME, 
	last_synced DATETIME, 
	highlighted_text VARCHAR, 
	highlight_color VARCHAR, 
	note_text VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE kobo_bookmark (
	id INTEGER NOT NULL, 
	kobo_reading_state_id INTEGER, 
	last_modified DATETIME, 
	location_source VARCHAR, 
	location_type VARCHAR, 
	location_value VARCHAR, 
	progress_percent FLOAT, 
	content_source_progress_percent FLOAT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(kobo_reading_state_id) REFERENCES kobo_reading_state (id)
);
CREATE TABLE kobo_reading_state (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	book_id INTEGER, 
	last_modified DATETIME, 
	priority_timestamp DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE kobo_statistics (
	id INTEGER NOT NULL, 
	kobo_reading_state_id INTEGER, 
	last_modified DATETIME, 
	remaining_time_minutes INTEGER, 
	spent_reading_minutes INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(kobo_reading_state_id) REFERENCES kobo_reading_state (id)
);
CREATE TABLE kobo_synced_books (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	book_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE kosync_progress (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	document VARCHAR NOT NULL, 
	progress VARCHAR NOT NULL, 
	percentage FLOAT NOT NULL, 
	device VARCHAR NOT NULL, 
	device_id VARCHAR, 
	timestamp TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id) ON DELETE CASCADE
);
CREATE TABLE magic_shelf (
	id INTEGER NOT NULL, 
	uuid VARCHAR, 
	name VARCHAR, 
	is_public INTEGER, 
	is_system BOOLEAN, 
	user_id INTEGER, 
	icon VARCHAR, 
	rules JSON, 
	kobo_sync BOOLEAN, 
	created DATETIME, 
	last_modified DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT unique_user_system_shelf_name UNIQUE (user_id, name, is_system), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
INSERT INTO "magic_shelf" VALUES(1,'f05cb0b7-23a1-4adb-96aa-9f828696dbca','Recently Added',0,1,1,'⏰','{"condition": "AND", "rules": [{"id": "timestamp", "field": "timestamp", "type": "date", "input": "text", "operator": "greater", "value": "2026-11-24"}]}',0,'2026-12-24 18:01:43.483620','2026-12-24 18:01:43.483625');
INSERT INTO "magic_shelf" VALUES(2,'e1360efb-4404-4654-b19e-ddf3dde9d0d0','Highly Rated',0,1,1,'⭐','{"condition": "AND", "rules": [{"id": "rating", "field": "rating", "type": "integer", "input": "select", "operator": "greater_or_equal", "value": 8}]}',0,'2026-12-24 18:01:43.485382','2026-12-24 18:01:43.485385');
INSERT INTO "magic_shelf" VALUES(3,'b75cf273-808a-43c3-8695-267d9499cec5','Currently Reading',0,1,1,'📖','{"condition": "AND", "rules": [{"id": "read_status", "field": "read_status", "type": "integer", "input": "radio", "operator": "equal", "value": 2}]}',0,'2026-12-24 18:01:43.486550','2026-12-24 18:01:43.486552');
INSERT INTO "magic_shelf" VALUES(4,'617719ac-344c-49f7-8544-fd40b56fd19e','Yet to Read',0,1,1,'📚','{"condition": "AND", "rules": [{"id": "read_status", "field": "read_status", "type": "integer", "input": "radio", "operator": "equal", "value": 0}]}',0,'2026-12-24 18:01:43.487641','2026-12-24 18:01:43.487644');
INSERT INTO "magic_shelf" VALUES(5,'3905a972-f7b9-493a-86f3-a525fb46c420','Recent Publications',0,1,1,'🌱','{"condition": "AND", "rules": [{"id": "pubdate", "field": "pubdate", "type": "date", "input": "text", "operator": "greater", "value": "2024-12-24"}]}',0,'2026-12-24 18:01:43.488508','2026-12-24 18:01:43.488513');
CREATE TABLE magic_shelf_cache (
	id INTEGER NOT NULL, 
	shelf_id INTEGER, 
	user_id INTEGER, 
	sort_param VARCHAR, 
	book_ids JSON, 
	total_count INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(shelf_id) REFERENCES magic_shelf (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE "oauthProvider" (
	id INTEGER NOT NULL, 
	provider_name VARCHAR, 
	oauth_client_id VARCHAR, 
	oauth_client_secret VARCHAR, 
	oauth_base_url VARCHAR, 
	oauth_authorize_url VARCHAR, 
	oauth_token_url VARCHAR, 
	oauth_userinfo_url VARCHAR, 
	oauth_admin_group VARCHAR, 
	metadata_url VARCHAR, 
	scope VARCHAR, 
	username_mapper VARCHAR, 
	email_mapper VARCHAR, 
	login_button VARCHAR, 
	active BOOLEAN, 
	PRIMARY KEY (id)
);
INSERT INTO "oauthProvider" VALUES(1,'github','github-client','not-a-secret',NULL,NULL,NULL,NULL,NULL,NULL,'openid profile email','preferred_username','email','OpenID Connect',1);
INSERT INTO "oauthProvider" VALUES(2,'google','google-client','not-a-secret',NULL,NULL,NULL,NULL,NULL,NULL,'openid profile email','preferred_username','email','OpenID Connect',1);
INSERT INTO "oauthProvider" VALUES(3,'generic','generic-client','not-a-secret','http://127.0.0.1:@PORT@','http://127.0.0.1:@PORT@/auth','http://127.0.0.1:@PORT@/token','http://127.0.0.1:@PORT@/userinfo',NULL,NULL,'openid profile email','preferred_username','email','OpenID Connect',1);
CREATE TABLE opds_magic_shelf_exposure (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	shelf_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT unique_user_opds_magic_shelf_exposure UNIQUE (user_id, shelf_id), 
	FOREIGN KEY(user_id) REFERENCES user (id), 
	FOREIGN KEY(shelf_id) REFERENCES magic_shelf (id)
);
CREATE TABLE opds_shelf_exposure (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	shelf_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT unique_user_opds_shelf_exposure UNIQUE (user_id, shelf_id), 
	FOREIGN KEY(user_id) REFERENCES user (id), 
	FOREIGN KEY(shelf_id) REFERENCES shelf (id)
);
CREATE TABLE registration (
	id INTEGER NOT NULL, 
	domain VARCHAR, 
	allow INTEGER, 
	PRIMARY KEY (id)
);
INSERT INTO "registration" VALUES(1,'%.%',1);
CREATE TABLE remote_auth_token (
	id INTEGER NOT NULL, 
	auth_token VARCHAR, 
	user_id INTEGER, 
	verified BOOLEAN, 
	expiration DATETIME, 
	token_type INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (auth_token), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE settings (
	id INTEGER NOT NULL, 
	mail_server VARCHAR, 
	mail_port INTEGER, 
	mail_use_ssl SMALLINT, 
	mail_login VARCHAR, 
	mail_password_e VARCHAR, 
	mail_password VARCHAR, 
	mail_from VARCHAR, 
	mail_size INTEGER, 
	mail_server_type SMALLINT, 
	mail_gmail_token JSON, 
	config_calibre_dir VARCHAR, 
	config_calibre_uuid VARCHAR, 
	config_calibre_split BOOLEAN, 
	config_calibre_split_dir VARCHAR, 
	config_external_port INTEGER, 
	config_certfile VARCHAR, 
	config_keyfile VARCHAR, 
	config_trustedhosts VARCHAR, 
	config_calibre_web_title VARCHAR, 
	config_books_per_page INTEGER, 
	config_random_books INTEGER, 
	config_authors_max INTEGER, 
	config_read_column INTEGER, 
	config_title_regex VARCHAR, 
	config_theme INTEGER, 
	config_log_level SMALLINT, 
	config_logfile VARCHAR, 
	config_access_log SMALLINT, 
	config_access_logfile VARCHAR, 
	config_uploading SMALLINT, 
	config_anonbrowse SMALLINT, 
	config_public_reg SMALLINT, 
	config_remote_login BOOLEAN, 
	config_use_https BOOLEAN, 
	config_kobo_sync BOOLEAN, 
	config_kobo_sync_magic_shelves BOOLEAN, 
	config_hardcover_sync BOOLEAN, 
	config_hardcover_annotations_sync BOOLEAN, 
	config_default_role SMALLINT, 
	config_default_show SMALLINT, 
	config_default_language VARCHAR(3), 
	config_default_locale VARCHAR(2), 
	config_columns_to_ignore VARCHAR, 
	config_denied_tags VARCHAR, 
	config_allowed_tags VARCHAR, 
	config_restricted_column SMALLINT, 
	config_denied_column_value VARCHAR, 
	config_allowed_column_value VARCHAR, 
	config_use_google_drive BOOLEAN, 
	config_google_drive_folder VARCHAR, 
	config_google_drive_watch_changes_response JSON, 
	config_use_goodreads BOOLEAN, 
	config_goodreads_api_key VARCHAR, 
	config_hardcover_token VARCHAR, 
	config_register_email BOOLEAN, 
	config_login_type INTEGER, 
	config_kobo_proxy BOOLEAN, 
	config_ldap_provider_url VARCHAR, 
	config_ldap_port SMALLINT, 
	config_ldap_authentication SMALLINT, 
	config_ldap_serv_username VARCHAR, 
	config_ldap_serv_password_e VARCHAR, 
	config_ldap_serv_password VARCHAR, 
	config_ldap_encryption SMALLINT, 
	config_ldap_cacert_path VARCHAR, 
	config_ldap_cert_path VARCHAR, 
	config_ldap_key_path VARCHAR, 
	config_ldap_dn VARCHAR, 
	config_ldap_user_object VARCHAR, 
	config_ldap_member_user_object VARCHAR, 
	config_ldap_openldap BOOLEAN, 
	config_ldap_group_object_filter VARCHAR, 
	config_ldap_group_members_field VARCHAR, 
	config_ldap_group_name VARCHAR, 
	config_kepubifypath VARCHAR, 
	config_converterpath VARCHAR, 
	config_binariesdir VARCHAR, 
	config_calibre VARCHAR, 
	config_rarfile_location VARCHAR, 
	config_upload_formats VARCHAR, 
	config_unicode_filename BOOLEAN, 
	config_embed_metadata BOOLEAN, 
	config_updatechannel INTEGER, 
	config_reverse_proxy_login_header_name VARCHAR, 
	config_allow_reverse_proxy_header_login BOOLEAN, 
	config_reverse_proxy_auto_create_users BOOLEAN, 
	config_ldap_auto_create_users BOOLEAN, 
	config_oauth_redirect_host VARCHAR, 
	config_disable_standard_login BOOLEAN, 
	config_enable_oauth_group_admin_management BOOLEAN, 
	schedule_start_time INTEGER, 
	schedule_duration INTEGER, 
	schedule_generate_book_covers BOOLEAN, 
	schedule_generate_series_covers BOOLEAN, 
	schedule_reconnect BOOLEAN, 
	schedule_metadata_backup BOOLEAN, 
	config_password_policy BOOLEAN, 
	config_password_min_length INTEGER, 
	config_password_number BOOLEAN, 
	config_password_lower BOOLEAN, 
	config_password_upper BOOLEAN, 
	config_password_character BOOLEAN, 
	config_password_special BOOLEAN, 
	config_session INTEGER, 
	config_ratelimiter BOOLEAN, 
	config_limiter_uri VARCHAR, 
	config_limiter_options VARCHAR, 
	config_check_extensions BOOLEAN, 
	PRIMARY KEY (id)
);
INSERT INTO "settings" VALUES(1,'mail.example.org',25,0,'mail@example.com',NULL,NULL,'automailer <mail@example.com>',26214400,0,'{}','@LIBRARY@','60110156-93b0-4c79-8763-d6fc0ab596c4',0,NULL,NULL,NULL,NULL,'','Calibre-Web Automated',60,4,0,0,'^(A|The|An|Der|Die|Das|Den|Ein|Eine|Einen|Dem|Des|Einem|Eines|Le|La|Les|L\''|Un|Une)\s+',1,20,'/dev/stdout',0,'/config/access.log',1,0,0,0,0,0,0,0,0,0,524287,'all','en',NULL,'','',0,'','',0,NULL,'{}',0,NULL,NULL,0,2,0,'example.org',389,0,'cn=admin,dc=example,dc=org',NULL,NULL,0,'','','','dc=example,dc=org','uid=%s','',1,'(&(objectclass=posixGroup)(cn=%s))','memberUid','calibreweb','','','',NULL,'/usr/bin/unrar','doc,azw3,docx,kfx,m4b,mp3,epub,html,cbr,pdf,fb2,opus,prc,kepub,cbt,wav,lit,rtf,flac,azw,m4a,ogg,djv,mobi,djvu,cb7,acsm,odt,cbz,mp4,kfx-zip,txt',0,1,0,NULL,0,0,1,'',0,1,4,10,1,0,0,0,1,8,1,1,1,1,1,1,1,'','',1);
CREATE TABLE shelf (
	id INTEGER NOT NULL, 
	uuid VARCHAR, 
	name VARCHAR, 
	is_public INTEGER, 
	user_id INTEGER, 
	kobo_sync BOOLEAN, 
	created DATETIME, 
	last_modified DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE shelf_archive (
	id INTEGER NOT NULL, 
	uuid VARCHAR, 
	user_id INTEGER, 
	last_modified DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
CREATE TABLE thumbnail (
	id INTEGER NOT NULL, 
	entity_id INTEGER, 
	uuid VARCHAR, 
	format VARCHAR, 
	type SMALLINT, 
	resolution SMALLINT, 
	filename VARCHAR, 
	generated_at DATETIME, 
	expiration DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (uuid)
);
CREATE TABLE user (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, 
	name VARCHAR(64), 
	email VARCHAR(120), 
	role SMALLINT, 
	password VARCHAR, 
	kindle_mail VARCHAR(120), 
	kindle_mail_subject VARCHAR(256), 
	locale VARCHAR(2), 
	sidebar_view INTEGER, 
	default_language VARCHAR(3), 
	denied_tags VARCHAR, 
	allowed_tags VARCHAR, 
	denied_column_value VARCHAR, 
	allowed_column_value VARCHAR, 
	view_settings JSON, 
	kobo_only_shelves_sync INTEGER, 
	opds_only_shelves_sync INTEGER, 
	hardcover_token VARCHAR, 
	theme INTEGER, 
	auto_send_enabled BOOLEAN, 
	allow_additional_ereader_emails BOOLEAN, 
	UNIQUE (name), 
	UNIQUE (email), 
	UNIQUE (hardcover_token)
);
INSERT INTO "user" VALUES(1,'admin','admin@example.org',479,'scrypt:32768:8:1$tLHOdASQItlLFkGZ$a4b923ce3778d77a6c1cc93e694b60bc3ab03b20f40790e737a9ff50f15ce119b9caa53adb1aa76da16e936664e771f4bcf753d62223a895a3fbf5d5bae9538f','','','en',524287,'all','','','','','{}',0,0,NULL,1,0,1);
INSERT INTO "user" VALUES(2,'Guest','no@email',32,'','','','en',1,'all','','','','','{}',0,0,NULL,1,0,1);
INSERT INTO "user" VALUES(3,'alice','alice@idp.example',0,NULL,'','','en',524287,'all','','','','','{}',0,0,NULL,1,0,1);
CREATE TABLE user_session (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	session_key VARCHAR, 
	random VARCHAR, 
	expiry INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user (id)
);
INSERT INTO "user_session" VALUES(1,3,'03f095a1c03fdce8fe2ea94737ef9d62c456faf66d67aac9e9d7b2f6548211aab71d5ce5c550e74c31a055e110b5ce1429cfcf4eb860fe2c460a0c6f830c7f59','6f35992d419dfbc0409b',1800813709);
CREATE INDEX ix_kobo_annotation_sync_user_annotation ON kobo_annotation_sync (user_id, annotation_id);
CREATE INDEX ix_kobo_annotation_sync_user_book ON kobo_annotation_sync (user_id, book_id);
CREATE INDEX ix_magic_shelf_cache_lookup ON magic_shelf_cache (shelf_id, user_id, sort_param);
CREATE INDEX ix_magic_shelf_cache_shelf_id ON magic_shelf_cache (shelf_id);
CREATE INDEX ix_magic_shelf_cache_user_id ON magic_shelf_cache (user_id);
CREATE INDEX ix_opds_shelf_exposure_user_id ON opds_shelf_exposure (user_id);
CREATE INDEX ix_opds_shelf_exposure_shelf_id ON opds_shelf_exposure (shelf_id);
CREATE INDEX ix_opds_magic_shelf_exposure_user_id ON opds_magic_shelf_exposure (user_id);
CREATE INDEX ix_opds_magic_shelf_exposure_shelf_id ON opds_magic_shelf_exposure (shelf_id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('user',3);
COMMIT;
