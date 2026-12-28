# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import shutil
import sqlite3
import sys

from cwa_paths import paths


def _give_to_app_user(path: str) -> None:
    """chown one file this script just created to the app user (abc).

    Only the new file: walking the whole config dir or library on every boot
    is what made start-up slow on large and network-mounted libraries.
    That is why NETWORK_SHARE_MODE doesn't skip it: a metadata.db left to root is
    read-only for the app, and no book can be imported. A share that refuses is logged.
    No-op unless running as root with abc present.
    """
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    try:
        import pwd
        entry = pwd.getpwnam("abc")
    except (ImportError, KeyError):
        return
    try:
        os.chown(path, entry.pw_uid, entry.pw_gid)
    except OSError as e:
        print(f"[cwa-auto-library] Could not set ownership of {path} to abc: {e}", flush=True)


def main():
    auto_lib = AutoLibrary()
    auto_lib.check_for_app_db()
    if auto_lib.check_for_existing_library():
        auto_lib.set_library_location()
    else: # No existing library found
        auto_lib.make_new_library()
        auto_lib.set_library_location()

    print(f"[cwa-auto-library] Library location successfully set to: {auto_lib.lib_path}")
    sys.exit(0)


class AutoLibrary:
    def __init__(self):
        self.config_dir = paths.config_dir()
        self.library_dir = paths.library_mount_dir()
        self.app_db = paths.app_db_path()

        self.empty_appdb = os.path.join(paths.empty_library_dir(), "app.db")
        self.empty_metadb = os.path.join(paths.empty_library_dir(), "metadata.db")

        self.metadb_path = None
        self.lib_path = None

    @property #getter
    def metadb_path(self):
        return self._metadb_path

    @metadb_path.setter
    def metadb_path(self, path):
        if path is None:
            self._metadb_path = None
            self.lib_path = None
        else:
            self._metadb_path = path
            self.lib_path = os.path.dirname(path)

    # Checks config_dir for an existing app.db, if one doesn't already exist it copies the empty one shipped in empty_library/ and sets its owner
    def check_for_app_db(self):
        files_in_config = [os.path.join(dirpath,f) for (dirpath, dirnames, filenames) in os.walk(self.config_dir) for f in filenames]
        db_files = [f for f in files_in_config if "app.db" in f]
        if len(db_files) == 0:
            print(f"[cwa-auto-library] No app.db found in {self.config_dir}, copying from {self.empty_appdb}")
            shutil.copyfile(self.empty_appdb, self.app_db)
            _give_to_app_user(self.app_db)
            print(f"[cwa-auto-library] app.db successfully copied to {self.config_dir}")
        else:
            return

    # Check for a metadata.db file in the given library dir and returns False if one doesn't exist
    # and True if one does exist, while also updating metadb_path to the path of the found metadata.db file
    # In the case of multiple metadata.db files, the user is notified and the one with the largest filesize is chosen
    def check_for_existing_library(self) -> bool: 
        files_in_library = []
        for dirpath, dirnames, filenames in os.walk(self.library_dir):
            # Synology @eaDir copies (metadata.db@SynoEAStream) and recycle bins are not libraries (#431)
            dirnames[:] = [d for d in dirnames if d.lower() not in ("@eadir", "#recycle", "#snapshot", "@recycle")]
            files_in_library.extend(os.path.join(dirpath, f) for f in filenames if "@syno" not in f.lower())
        # Consider metadata.db files across subfolders, but ignore SQLite sidecars created by WAL/journal modes
        db_files = []
        for f in files_in_library:
            base = os.path.basename(f)
            if "metadata.db" in base and not (base.endswith("-wal") or base.endswith("-shm") or base.endswith("-journal")):
                db_files.append(f)
        if len(db_files) == 1:
            self.metadb_path = db_files[0]
            print(f"[cwa-auto-library]: Existing library found at {self.lib_path}, mounting now...")
            return True
        elif len(db_files) > 1:
            print("[cwa-auto-library]: Multiple metadata.db files found in library directory:\n")
            for db in db_files:
                print(f"    - {db} | Size: {os.path.getsize(db)}")
            db_sizes = [os.path.getsize(f) for f in db_files]
            index_of_biggest_db = max(range(len(db_sizes)), key=db_sizes.__getitem__)
            self.metadb_path = db_files[index_of_biggest_db]
            print(f"\n[cwa-auto-library]: Automatically mounting the largest database using the following db file - {db_files[index_of_biggest_db]} ...")
            print(f"\n[cwa-auto-library]: If this is unwanted, please ensure only 1 metadata.db file / only your desired Calibre Database exists in '{self.library_dir}', then restart the container")
            return True
        else:
            return False

    # Sets the library's location in the web app's settings (app.db)
    def set_library_location(self):
        if self.metadb_path is not None and os.path.exists(self.metadb_path):
            self.update_calibre_web_db()
            return
        else:
            print("[cwa-auto-library]: ERROR: metadata.db found but not mounted")
            sys.exit(1)

    # Uses sql to update CW's app.db with the correct library location (config_calibre_dir in the settings table)
    def update_calibre_web_db(self):
        if os.path.exists(self.metadb_path): # type: ignore
            try:
                print("[cwa-auto-library]: Updating Settings Database with library location...")
                con = sqlite3.connect(self.app_db, timeout=30)
                cur = con.cursor()
                cur.execute("UPDATE settings SET config_calibre_dir = ?", (self.lib_path,))
                con.commit()
                return
            except Exception as e:
                print("[cwa-auto-library]: ERROR: Could not update Calibre Web Database")
                print(e)
                sys.exit(1)
        else:
            print(f"[cwa-auto-library]: ERROR: app.db in {self.app_db} not found")
            sys.exit(1)

    # Uses the empty metadata.db shipped in empty_library/ to create a new library
    def make_new_library(self):
        print("[cwa-auto-library]: No existing library found. Creating new library...")
        new_db = os.path.join(self.library_dir, "metadata.db")
        shutil.copyfile(self.empty_metadb, new_db)
        _give_to_app_user(new_db)
        self.metadb_path = f"{self.library_dir}/metadata.db"
        return


if __name__ == '__main__':
    main()