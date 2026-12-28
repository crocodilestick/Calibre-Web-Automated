# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import argparse
import atexit
import logging
import os
import re
import signal
import sys
import shutil
import tempfile
from collections import deque
from pathlib import Path
import subprocess
from datetime import datetime
import sqlite3

from cwa_db import CWA_DB
from cwa_paths import paths
import cwa_lock
from cwa_writer import WriterError, library_writer
from cwa_kepub_names import kepub_names
from kindle_epub_fixer import EPUBFixer

### Global Variables
convert_library_log_file = paths.config_path("convert-library.log")

# Define the logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Set the logging level
# Create a FileHandler
file_handler = logging.FileHandler(convert_library_log_file, mode='w', encoding='utf-8')
# Create a Formatter and set it for the handler
LOG_FORMAT = '%(message)s'
formatter = logging.Formatter(LOG_FORMAT)
file_handler.setFormatter(formatter)
# Add the handler to the logger
logger.addHandler(file_handler)

def print_and_log(string) -> None:
    """ Ensures the provided string is passed to STDOUT and stored in the runs log file """
    logger.info(string)
    print(string)


# Only one conversion run at a time; exit with code 2 if another live run holds
# the lock. The kernel releases it when the holder dies (see cwa_lock).
if not cwa_lock.acquire("convert_library"):
    print_and_log("[convert-library]: CANCELLING... convert-library was initiated but is already running")
    logger.info(f"\nCWA Convert Library Service - Run Cancelled: {datetime.now()}")
    sys.exit(2)

# The ebook-convert or kepubify process currently running, if any, so Cancel
# (SIGTERM) can stop it instead of leaving it converting in the background.
_current_child = None

# Each run works in its own directory beside the shared conversion_tmp_dir.
# ingest_processor.py rmtree()s the shared one at the end of every import, and
# Convert Library used to empty it after every book, under separate locks, so
# each could delete the file the other was working on. Keep the prefix and the
# "<prefix><pid>_" naming in sync with remove_convert_library_tmp_dirs() in
# cps/cwa_functions.py.
PRIVATE_TMP_PREFIX = ".cwa_convert_library_"


def private_tmp_parents(shared_tmp_dir: str) -> list[str]:
    """Where the working directory may live: beside the shared one, else the system temp dir."""
    beside = os.path.dirname(os.path.normpath(shared_tmp_dir)) or "."
    return list(dict.fromkeys([beside, tempfile.gettempdir()]))


def make_private_tmp_dir(shared_tmp_dir: str) -> str:
    """Create this run's working directory and return it with a trailing slash.

    It goes beside the shared one, or in the system temp dir when that parent
    can't be written to (a tmp dir mounted at /cwa-tmp has "/" as its parent).
    The name carries this process's PID so Cancel can remove exactly this run's
    directory. Leftovers from killed runs are removed first: the caller holds the
    convert_library flock, so no other live run can be using them.
    """
    parents = private_tmp_parents(shared_tmp_dir)
    for parent in parents:
        for leftover in Path(parent).glob(PRIVATE_TMP_PREFIX + "*"):
            shutil.rmtree(leftover, ignore_errors=True)
    prefix = f"{PRIVATE_TMP_PREFIX}{os.getpid()}_"
    path = None
    for parent in parents:
        try:
            path = tempfile.mkdtemp(prefix=prefix, dir=parent)
            break
        except OSError as error:
            print_and_log(f"[convert-library]: Could not create a working directory in {parent} ({error})")
    if path is None:
        raise OSError("no writable place for Convert Library's working directory")
    atexit.register(shutil.rmtree, path, True)
    return path + "/"


def _stop_on_sigterm(signum, frame):
    """Stop the running tool, then exit normally so atexit removes the working dir.

    The web UI's Cancel sends SIGTERM. Python's default for SIGTERM exits without
    running atexit and leaves the child running, so a cancelled run kept
    converting in the background.
    """
    child = _current_child
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
    print_and_log("[convert-library]: Cancelled, stopping now...")
    sys.exit(128 + signum)


backup_destinations = {
        entry.name: entry.path
        for entry in os.scandir(paths.processed_books_dir())
        if entry.is_dir()
    }


class LibraryConverter:
    def __init__(self, args) -> None:
        self.args = args
        self.verbose = getattr(args, 'verbose', False)  # Safe attribute access

        self.db = CWA_DB()
        self.cwa_settings = self.db.cwa_settings
        self.target_format = self.cwa_settings['auto_convert_target_format']
        
        # Validate target format
        if not self.target_format or not isinstance(self.target_format, str):
            raise ValueError(f"Invalid target format configuration: {self.target_format}. Must be a non-empty string.")
        
        # Enhanced convert_ignored_formats handling
        ignored_formats_setting = self.cwa_settings.get('auto_convert_ignored_formats', [])
        if isinstance(ignored_formats_setting, str):
            # Handle single string
            self.convert_ignored_formats = [ignored_formats_setting] if ignored_formats_setting else []
        elif isinstance(ignored_formats_setting, list):
            # Handle list, filter out empty/None values
            self.convert_ignored_formats = [f for f in ignored_formats_setting if f and isinstance(f, str)]
        else:
            # Fallback for unexpected types
            print_and_log(f"[convert-library]: WARNING - Unexpected type for auto_convert_ignored_formats: {type(ignored_formats_setting)}. Using empty list.")
            self.convert_ignored_formats = []

        if self.verbose and self.convert_ignored_formats:
            print_and_log(f"[convert-library]: Ignoring formats: {', '.join(self.convert_ignored_formats)}")
            
        self.kindle_epub_fixer = self.cwa_settings['kindle_epub_fixer']

        self.supported_book_formats = {'acsm', 'azw', 'azw3', 'azw4', 'cbz', 'cbr', 'cb7', 'cbc', 'chm', 'djv', 'djvu', 'docm', 'docx', 'epub', 'fb2', 'fbz', 'htm', 'html', 'htmlz', 'kepub', 'lit', 'lrf', 'markdown', 'md', 'mobi', 'odt', 'pdf', 'prc', 'pdb', 'pml', 'pmlz', 'rb', 'rtf', 'shtm', 'shtml', 'snb', 'tcr', 'text', 'textile', 'txt', 'txtz', 'xhtm', 'xhtml', 'kfx', 'kfx-zip'}
        # Best source first. A list, not a set: a set's order changes from run to run,
        # so the source picked for a book with several formats was random. KEPUB was
        # missing, so KEPUB-only books never converted to EPUB (#1650).
        self.hierarchy_of_success = ['epub', 'kepub', 'lit', 'mobi', 'azw', 'azw3', 'fb2', 'fbz', 'azw4', 'prc', 'odt', 'lrf', 'pdb', 'cbz', 'pml', 'pmlz', 'rb', 'cbr', 'cb7', 'cbc', 'chm', 'djvu', 'djv', 'snb', 'tcr', 'pdf', 'docx', 'docm', 'rtf', 'html', 'htm', 'xhtml', 'xhtm', 'shtml', 'shtm', 'htmlz', 'txtz', 'md', 'markdown', 'textile', 'txt', 'text', 'kfx', 'kfx-zip']

        self.current_book = 1
        self.ingest_folder, self.library_dir, self.shared_tmp_dir = self.get_dirs()
        self.tmp_conversion_dir = make_private_tmp_dir(self.shared_tmp_dir)

        # HOME under the config dir (plugins); --no-sandbox when running as root
        self.calibre_env = paths.calibre_env()
        # Gets split library info from app.db and sets library dir to the split dir if split library is enabled
        self.split_library = self.get_split_library()
        if self.split_library:
            self.library_dir = self.split_library["split_path"]
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(self.split_library["db_path"], "metadata.db")
        self.to_convert = self.get_books_to_convert()


    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        con = sqlite3.connect(paths.app_db_path(), timeout=30)
        cur = con.cursor()
        split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

        if split_library:
            split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
            db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
            con.close()
            return {
                "split_path":split_path,
                "db_path":db_path
                }
        else:
            con.close()
            return None


    def get_dirs(self) -> tuple[str, str, str]:
        ingest_folder = f"{paths.ingest_dir()}/"
        library_dir = f"{paths.library_dir()}/"
        tmp_conversion_dir = f"{paths.conversion_tmp_dir()}/"

        return ingest_folder, library_dir, tmp_conversion_dir

    def get_library_book_formats(self) -> dict[int, list[str]]:
        """Returns a dictionary of formats for all books in the library.
        The key is the book ID and the value is a list of format paths."""
        if self.verbose:
            print_and_log(f"[convert-library]: Retrieving book format information from library: {self.library_dir}")
        try:
            book_formats = library_writer(self.library_dir, self.calibre_env).list_formats(paths=True)
        except WriterError as e:
            print_and_log(f"[convert-library]: Could not list the library's formats: {e}")
            if e.output:
                print_and_log(f"[convert-library]: calibredb output: {e.output}")
            return {}
        except Exception as e:
            print_and_log(f"[convert-library]: Unexpected error retrieving book formats: {e}")
            return {}
        if not book_formats:
            print_and_log("[convert-library]: No books found in library database.")
        elif self.verbose:
            print_and_log(f"[convert-library]: Found {len(book_formats)} books with format information")
        return book_formats

    def get_books_to_convert(self):
        """Returns a list of book format paths to convert."""
        library_formats = self.get_library_book_formats()

        if not library_formats:
            print_and_log("[convert-library]: No books found in library or unable to retrieve format information.")
            return []

        # Filter out books already in the target format (case-insensitive)
        books_with_target_format = set()
        for book_id, formats in library_formats.items():
            for format_path in formats:
                if not format_path or not isinstance(format_path, str):
                    continue
                try:
                    if format_path.lower().endswith(f'.{self.target_format.lower()}'):
                        books_with_target_format.add(book_id)
                        break  # No need to check other formats for this book
                except (AttributeError, UnicodeError):
                    # Skip problematic format paths
                    if self.verbose:
                        print_and_log(f"[convert-library]: Skipping problematic format path: {format_path}")
                    continue
        
        if self.verbose:
            print_and_log(f"[convert-library]: Found {len(books_with_target_format)} books already in {self.target_format} format")

        books_to_convert = [book_id for book_id in library_formats.keys() 
                           if book_id not in books_with_target_format]
        
        if self.verbose:
            print_and_log(f"[convert-library]: {len(books_to_convert)} books need conversion to {self.target_format}")

        # Filter out source formats the user chose to ignore.
        hierarchy_of_success_formats = [format for format in self.hierarchy_of_success if format not in self.convert_ignored_formats]

        if not hierarchy_of_success_formats:
            print_and_log("[convert-library]: WARNING - No valid source formats available after applying ignored formats filter. No conversions will be performed.")
            return []

        if self.convert_ignored_formats:
            print_and_log(f"{', '.join(self.convert_ignored_formats)} in list of user-defined ignored formats for conversion. To change this, navigate to the CWA Settings panel from the Settings page in the Web UI.")

        # Will only contain a single filepath for each book without an existing file in
        # the target format in the format with the highest available conversion success
        # rate, where that filepath is allow to be converted
        to_convert = []

        for book_id in books_to_convert:
            book_formats = library_formats.get(book_id, [])
            if not book_formats:
                if self.verbose:
                    print_and_log(f"[convert-library]: Skipping book {book_id} - no formats found")
                continue
                
            # If multiple formats for a book exist, only the one with the highest
            # success rate will be converted and the rest will be left alone
            for format_ext in hierarchy_of_success_formats:
                if not format_ext or not isinstance(format_ext, str):
                    continue  # Skip invalid format extensions
                    
                # Case-insensitive format matching and file existence validation
                source_formats = []
                for filepath in book_formats:
                    if not filepath or not isinstance(filepath, str):
                        continue
                    try:
                        if (filepath.lower().endswith(f'.{format_ext.lower()}') 
                            and os.path.exists(filepath)):
                            source_formats.append(filepath)
                    except (OSError, AttributeError, UnicodeError):
                        # Skip files with problematic paths
                        if self.verbose:
                            print_and_log(f"[convert-library]: Skipping problematic file path: {filepath}")
                        continue
                if source_formats:
                    to_convert.append(source_formats[0])
                    if self.verbose:
                        print_and_log(f"[convert-library]: Selected {source_formats[0]} for conversion (format: {format_ext})")
                    break
            else:
                # No valid source format found for this book
                if self.verbose:
                    available_formats = []
                    for f in book_formats:
                        if f and os.path.exists(f):
                            try:
                                ext = os.path.splitext(f)[1][1:].lower()
                                if ext:  # Only add non-empty extensions
                                    available_formats.append(ext)
                            except (IndexError, AttributeError):
                                continue  # Skip malformed paths
                    print_and_log(f"[convert-library]: No suitable source format found for book {book_id}. Available: {available_formats}, Hierarchy: {hierarchy_of_success_formats}")

        return to_convert


    def backup(self, input_file, backup_type):
        try:
            output_path = backup_destinations[backup_type]
            shutil.copy2(input_file, output_path)
        except Exception as e:
            print_and_log(f"[convert-library]: ERROR - The following error occurred when trying to copy {input_file} to {output_path}:\n{e}")


    def convert_library(self) -> int:
        """Convert every book in to_convert; returns how many were converted and imported."""
        converted = 0
        for file in self.to_convert:
            filename = os.path.basename(file)
            file_extension = Path(file).suffix

            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Converting {filename} from {file_extension} format to {self.target_format} format...")
            # Someone may have removed the working directory since the last book.
            self.ensure_tmp_conversion_dir()

            try: # Get Calibre Library Book ID from the immediate book folder (e.g., "Title (6120)")
                book_folder = os.path.basename(os.path.dirname(file))
                m = re.search(r"\((\d+)\)$", book_folder)
                book_id = m.group(1)  # type: ignore[attr-defined]
            except Exception as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) A Calibre Library Book ID could not be determined for {file}. Make sure the structure of your calibre library matches the following example:\n")
                print_and_log("Terry Goodkind/")
                print_and_log("└── Wizard's First Rule (6120)")
                print_and_log("    ├── cover.jpg")
                print_and_log("    ├── metadata.opf")
                print_and_log("    └── Wizard's First Rule - Terry Goodkind.epub")

                self.backup(file, backup_type="failed")
                self.current_book += 1
                continue

            if self.target_format == "kepub":
                convert_successful, target_filepath = self.convert_to_kepub(file, file_extension)
                if not convert_successful:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} was unsuccessful. Moving to next book...")
                    self.current_book += 1
                    continue
            else:
                try: # Convert Book to target format (target is not kepub)
                    target_filepath = f"{self.tmp_conversion_dir}{Path(file).stem}.{self.target_format}"
                    self._run_streaming([paths.calibre_bin('ebook-convert'), file, target_filepath,
                                         *paths.calibre_convert_args(target_filepath, file)], env=self.calibre_env)

                    if self.cwa_settings['auto_backup_conversions']:
                        self.backup(file, backup_type="converted")

                    self.db.conversion_add_entry(os.path.basename(target_filepath),
                                                Path(file).suffix,
                                                self.target_format,
                                                str(self.cwa_settings["auto_backup_conversions"]))

                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} to {self.target_format} format successful!") # Removed as of V3.0.0 - Removing old version from library...
                except subprocess.CalledProcessError as e:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} was unsuccessful. See the following error:\n{e}{self._output_tail(e)}")
                    self.current_book += 1
                    continue

            if self.target_format == "epub" and self.kindle_epub_fixer:
                try:
                    EPUBFixer().process(input_path=target_filepath)
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Resulting EPUB file successfully processed by CWA-EPUB-Fixer!")
                except Exception as e:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred while processing {os.path.basename(target_filepath)} with the kindle-epub-fixer. See the following error:\n{e}")

            try: # Import converted book to library. As of V3.0.0, "add_format" is used instead of "add"
                library_writer(self.library_dir, self.calibre_env).add_format(book_id, target_filepath)

                if self.cwa_settings['auto_backup_imports']:
                    self.backup(target_filepath, backup_type="imported")

                self.db.import_add_entry(os.path.basename(target_filepath),
                                        str(self.cwa_settings["auto_backup_imports"]))

                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Import of {os.path.basename(target_filepath)} successfully completed!")
            except WriterError as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Import of {os.path.basename(target_filepath)} was not successfully completed. Converted file moved to {paths.processed_books_dir("failed", os.path.basename(target_filepath))}. See the following error:\n{e}")
                try:
                    output_path = paths.processed_books_dir("failed", os.path.basename(target_filepath))
                    shutil.move(target_filepath, output_path)
                except Exception as e:
                    print_and_log(f"[convert-library]: ERROR - The following error occurred when trying to move {target_filepath} to {output_path}:\n{e}")
                self.current_book += 1
                continue

            self.empty_tmp_con_dir()
            converted += 1
            self.current_book += 1
            continue

        return converted


    def convert_to_kepub(self, filepath:str ,import_format:str) -> tuple[bool, str]:
        """Kepubify is limited in that it can only convert from epub to kepub, therefore any files not already in epub need to first be converted to epub, and then to kepub"""
        # import_format is Path.suffix, so ".epub" with the dot; it is logged as is.
        if import_format.lstrip(".").lower() == "epub":
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) File already in epub format, converting directly to kepub...")

            if self.cwa_settings['auto_backup_conversions']:
                self.backup(filepath, backup_type="converted")

            epub_filepath = filepath
            epub_ready = True
        else:
            print_and_log(f"\n[convert-library]: ({self.current_book}/{len(self.to_convert)}) *** NOTICE TO USER: Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results***\n")
            try: # Convert book to epub format so it can then be converted to kepub
                epub_filepath = f"{self.tmp_conversion_dir}{Path(filepath).stem}.epub"
                self._run_streaming([paths.calibre_bin('ebook-convert'), filepath, epub_filepath,
                                     *paths.calibre_convert_args(epub_filepath, filepath)], env=self.calibre_env)

                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(filepath, backup_type="converted")

                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Intermediate conversion of {os.path.basename(filepath)} to epub from {import_format} successful, now converting to kepub...")
                epub_ready = True
            except subprocess.CalledProcessError as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Intermediate conversion of {os.path.basename(filepath)} to epub was unsuccessful. Cancelling kepub conversion and moving on to next file. See the following error:\n{e}{self._output_tail(e)}")
                return False, ""

        if epub_ready:
            epub_filepath = Path(epub_filepath)
            target_filepath = f"{self.tmp_conversion_dir}{epub_filepath.stem}.kepub"
            try:
                source = kepub_names.plain_names(epub_filepath, self.tmp_conversion_dir)
                self._run_streaming(
                    [paths.tool_bin('kepubify', 'CWA_KEPUBIFY_PATH'), '--inplace', '--calibre', '--output', self.tmp_conversion_dir, source])
                kepub_names.encoded_names(target_filepath, epub_filepath)

                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(filepath, backup_type="converted")

                self.db.conversion_add_entry(epub_filepath.stem,
                                            import_format,
                                            self.target_format,
                                            str(self.cwa_settings["auto_backup_conversions"]))

                return True, target_filepath
            except subprocess.CalledProcessError as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) CON_ERROR: {os.path.basename(filepath)} could not be converted to kepub due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{e.stderr}")
                self.backup(epub_filepath, backup_type="failed")
                return False, ""
        else:
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred when converting the original {import_format} to epub. Cancelling kepub conversion and moving on to next file...")
            return False, ""


    def _run_streaming(self, args, env=None) -> None:
        """Run a command, stream its combined output, and raise on a non-zero exit.

        subprocess.Popen never raises CalledProcessError, so the handlers around
        the old inline Popen blocks never ran and a failed conversion was logged
        as a success.
        """
        global _current_child
        args = [str(a) for a in args]
        # Only the tail is needed to explain a failure; a verbose conversion of a
        # large PDF can print tens of thousands of lines.
        output_tail = deque(maxlen=200)
        try:
            with subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                text=True,
                encoding='utf-8',
                errors='replace',
            ) as process:
                _current_child = process
                try:
                    for line in process.stdout:  # combined stdout and stderr
                        output_tail.append(line)
                        if self.verbose:
                            print_and_log(line)
                        else:
                            print(line)
                finally:
                    _current_child = None
        except OSError as error:
            # A missing or unexecutable tool fails this book, not the whole run.
            raise subprocess.CalledProcessError(127, args, output=str(error), stderr=str(error)) from error

        if process.returncode != 0:
            output = ''.join(output_tail)
            raise subprocess.CalledProcessError(process.returncode, args, output=output, stderr=output)


    @staticmethod
    def _output_tail(error, lines=20) -> str:
        """The last lines a failed command printed, for the log file. Without
        --verbose the tool's own output only reaches the container's stdout."""
        output = (getattr(error, "output", None) or "").strip()
        if not output:
            return ""
        return "\n" + "\n".join(output.splitlines()[-lines:])


    def ensure_tmp_conversion_dir(self):
        """Recreate the working directory if it has gone missing."""
        if os.path.isdir(self.tmp_conversion_dir):
            return
        try:
            Path(self.tmp_conversion_dir).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            print_and_log(f"[convert-library]: WARN - Could not recreate the working directory {self.tmp_conversion_dir}: {error}")


    def empty_tmp_con_dir(self):
        try:
            self.ensure_tmp_conversion_dir()
            files = os.listdir(self.tmp_conversion_dir)
            for file in files:
                file_path = os.path.join(self.tmp_conversion_dir, file)
                if os.path.isfile(file_path):
                    os.remove(file_path)
        except OSError:
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred while emptying {self.tmp_conversion_dir}.")


def main():
    parser = argparse.ArgumentParser(
        prog='convert-library',
        description='Made for the purpose of converting ebooks in a calibre library to the users specified target format (default epub)'
    )

    parser.add_argument('--verbose', '-v', action='store_true', required=False, dest='verbose', help='When passed, the output from the ebook-convert command will be included in what is shown to the user in the Web UI', default=False)
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    logger.info(f"CWA Convert Library Service - Run Started: {datetime.now()}\n")
    converter = LibraryConverter(args)
    if len(converter.to_convert) > 0:
        converted = converter.convert_library()
    else:
        print_and_log(f'[convert-library]: No books found in library without a copy in the target format ({converter.target_format}). Exiting now...')
        logger.info(f"\nCWA Convert Library Service - Run Ended: {datetime.now()}")
        sys.exit(0)

    failed = len(converter.to_convert) - converted
    if failed:
        print_and_log(f"\n[convert-library]: Library conversion complete. {converted} of {len(converter.to_convert)} books converted; {failed} failed, see the errors above. Exiting now...")
    else:
        print_and_log(f"\n[convert-library]: Library conversion complete! {converted} books converted! Exiting now...")
    logger.info(f"\nCWA Convert Library Service - Run Ended: {datetime.now()}")
    sys.exit(0)


if __name__ == "__main__":
    main()