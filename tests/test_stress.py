from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from save_your_memory.locking import IndexLock
from save_your_memory.paths import stable_wiki_path
from save_your_memory.store import Catalog


PROJECT_ROOT = Path(__file__).resolve().parents[1]

SMALL_GROUPS = ("alpha", "beta", "gamma")
SMALL_FILES_PER_GROUP = 16
EXPECTED_FILE_COUNT = 49
EXPECTED_DIRECTORY_COUNT = 3
EXPECTED_INITIAL_RECORD_COUNT = 52
CHUNK_BYTES = 4096
MAX_FILE_BYTES = 512 * 1024
LARGE_RECORD_COUNT = 4200
INDEX_TIMEOUT_SECONDS = 20
QUERY_TIMEOUT_SECONDS = 10
QUERY_WALL_CLOCK_LIMIT_SECONDS = 10.0


def _write_stress_fixture(base: Path) -> tuple[Path, Path, Path, str]:
    root = base / "source"
    home = base / "memory"
    root.mkdir()

    for group in SMALL_GROUPS:
        directory = root / group
        directory.mkdir()
        for index in range(SMALL_FILES_PER_GROUP):
            marker = f"fixture-token-{group}-{index:02d}"
            content = (
                (
                    "shared-stress-evidence "
                    f"group={group} document={index:02d} {marker}\n"
                    "This fixed document keeps the small-file corpus deterministic.\n"
                )
                * 12
            )
            (directory / f"doc-{index:02d}.txt").write_text(
                content, encoding="utf-8"
            )

    large_content = "\n".join(
        f"large-stress-record-{index:05d} "
        f"persistent-query-marker-{index % 11:02d}"
        for index in range(LARGE_RECORD_COUNT)
    ) + "\n"
    (root / "large-file.txt").write_text(large_content, encoding="utf-8")

    env_file = base / "stress.env"
    env_file.write_text(
        f'SAVE_YOUR_MEMORY_ROOT="{root}"\n'
        f'SAVE_YOUR_MEMORY_HOME="{home}"\n'
        f'SAVE_YOUR_MEMORY_MAX_FILE_BYTES="{MAX_FILE_BYTES}"\n'
        f'SAVE_YOUR_MEMORY_CHUNK_BYTES="{CHUNK_BYTES}"\n',
        encoding="utf-8",
    )
    return root, home, env_file, large_content


class StressFixtureTests(unittest.TestCase):
    @staticmethod
    def _process_environment() -> dict[str, str]:
        environment = os.environ.copy()
        for key in (
            "SAVE_YOUR_MEMORY_ROOT",
            "SAVE_YOUR_MEMORY_HOME",
            "SAVE_YOUR_MEMORY_ENV_FILE",
            "SAVE_YOUR_MEMORY_MAX_FILE_BYTES",
            "SAVE_YOUR_MEMORY_CHUNK_BYTES",
        ):
            environment.pop(key, None)
        return environment

    def _run_cli(
        self, env_file: Path, *arguments: str, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "save_your_memory",
                "--env-file",
                str(env_file),
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            env=self._process_environment(),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=timeout,
        )

    @staticmethod
    def _json_payload(
        completed: subprocess.CompletedProcess[str],
    ) -> dict[str, object]:
        if completed.returncode != 0:
            raise AssertionError(
                f"CLI failed with {completed.returncode}: {completed.stderr}"
            )
        return json.loads(completed.stdout)

    @staticmethod
    def _catalog_counts(database: Path) -> tuple[int, int, int]:
        with closing(sqlite3.connect(database)) as connection:
            entries = connection.execute(
                "SELECT count(*) FROM catalog_entries"
            ).fetchone()[0]
            chunks = connection.execute(
                "SELECT count(*) FROM catalog_chunks"
            ).fetchone()[0]
            search_rows = connection.execute(
                "SELECT count(*) FROM catalog_search"
            ).fetchone()[0]
        return int(entries), int(chunks), int(search_rows)

    def test_incremental_index_and_query_keep_large_corpus_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root, home, env_file, large_content = _write_stress_fixture(base)

            first = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            first_payload = self._json_payload(first)
            first_sync = first_payload["sync"]
            self.assertEqual(first_sync["added"], EXPECTED_INITIAL_RECORD_COUNT)
            self.assertEqual(first_sync["updated"], 0)
            self.assertEqual(first_sync["unchanged"], 0)
            self.assertEqual(first_sync["removed"], 0)
            self.assertEqual(first_sync["extraction_errors"], 0)
            self.assertEqual(first_sync["changed_path_count"], EXPECTED_INITIAL_RECORD_COUNT)

            entries, chunks, search_rows = self._catalog_counts(home / "index.sqlite3")
            self.assertEqual(entries, EXPECTED_INITIAL_RECORD_COUNT)
            self.assertGreater(chunks, EXPECTED_FILE_COUNT)
            self.assertEqual(chunks, search_rows)

            changed_path = root / "beta" / "doc-07.txt"
            changed_path.write_text(
                changed_path.read_text(encoding="utf-8")
                + "incremental-update-marker\n",
                encoding="utf-8",
            )
            added_path = root / "incremental-added.txt"
            added_path.write_text(
                "incremental-added-marker shared-stress-evidence\n",
                encoding="utf-8",
            )

            second = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            second_payload = self._json_payload(second)
            second_sync = second_payload["sync"]
            self.assertEqual(second_sync["added"], 1)
            self.assertEqual(second_sync["updated"], 1)
            self.assertEqual(second_sync["unchanged"], EXPECTED_INITIAL_RECORD_COUNT - 1)
            self.assertEqual(second_sync["removed"], 0)
            self.assertEqual(
                set(second_sync["changed_path_sample"]),
                {"beta/doc-07.txt", "incremental-added.txt"},
            )

            entries, chunks_after, search_rows = self._catalog_counts(
                home / "index.sqlite3"
            )
            self.assertEqual(entries, EXPECTED_INITIAL_RECORD_COUNT + 1)
            self.assertEqual(chunks_after, search_rows)
            self.assertGreaterEqual(chunks_after, chunks)

            with Catalog(home / "index.sqlite3", chunk_bytes=CHUNK_BYTES) as catalog:
                large_record = catalog.get("large-file.txt")
                self.assertIsNotNone(large_record)
                self.assertEqual(large_record.content, large_content)

                query_started = time.perf_counter()
                broad_hits = catalog.search("shared-stress-evidence", limit=5)
                query_elapsed = time.perf_counter() - query_started
                marker_hits = catalog.search(
                    "incremental-update-marker", limit=3
                )

            self.assertLess(
                query_elapsed,
                QUERY_WALL_CLOCK_LIMIT_SECONDS,
                "bounded corpus query exceeded the safety ceiling",
            )
            self.assertEqual(len(broad_hits), 5)
            self.assertEqual(
                len({hit.relative_path for hit in broad_hits}), len(broad_hits)
            )
            self.assertEqual(
                [hit.relative_path for hit in marker_hits], ["beta/doc-07.txt"]
            )

            third = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            third_payload = self._json_payload(third)
            third_sync = third_payload["sync"]
            self.assertEqual(third_sync["added"], 0)
            self.assertEqual(third_sync["updated"], 0)
            self.assertEqual(third_sync["unchanged"], EXPECTED_INITIAL_RECORD_COUNT + 1)
            self.assertEqual(third_sync["removed"], 0)
            self.assertEqual(third_sync["changed_path_count"], 0)

    def test_interrupted_index_rerun_rebuilds_large_wiki_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            _, home, env_file, _ = _write_stress_fixture(base)

            first = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            first_payload = self._json_payload(first)
            self.assertEqual(
                first_payload["compiled"]["source_pages"], EXPECTED_FILE_COUNT
            )

            damaged_page = home / stable_wiki_path("alpha/doc-03.txt")
            missing_page = home / stable_wiki_path("large-file.txt")
            damaged_page.write_text("partial page from interrupted run\n", encoding="utf-8")
            missing_page.unlink()
            (home / ".index-in-progress").write_text(
                "interrupted fixture run\n", encoding="ascii"
            )

            recovered = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            recovered_payload = self._json_payload(recovered)
            recovered_sync = recovered_payload["sync"]
            recovered_compiled = recovered_payload["compiled"]

            self.assertEqual(recovered_sync["added"], 0)
            self.assertEqual(recovered_sync["updated"], 0)
            self.assertEqual(recovered_sync["unchanged"], EXPECTED_INITIAL_RECORD_COUNT)
            self.assertEqual(recovered_sync["changed_path_count"], 0)
            self.assertEqual(recovered_compiled["source_pages"], EXPECTED_FILE_COUNT)
            self.assertEqual(recovered_compiled["removed_pages"], 0)
            self.assertFalse((home / ".index-in-progress").exists())
            self.assertIn(
                "fixture-token-alpha-03",
                damaged_page.read_text(encoding="utf-8"),
            )
            self.assertIn(
                "large-stress-record-04199",
                missing_page.read_text(encoding="utf-8"),
            )

            linted = self._run_cli(
                env_file, "lint", "--json", timeout=QUERY_TIMEOUT_SECONDS
            )
            lint_payload = self._json_payload(linted)
            self.assertEqual(lint_payload, {"command": "lint", "issues": [], "ok": True})

    def test_fts_rebuild_from_partial_index_restores_large_corpus_search(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            _, home, env_file, _ = _write_stress_fixture(base)
            indexed = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            self._json_payload(indexed)
            database = home / "index.sqlite3"

            with closing(sqlite3.connect(database)) as connection:
                deleted_row = connection.execute(
                    """
                    SELECT id, relative_path, content, ngrams
                    FROM catalog_chunks
                    WHERE content LIKE '%large-stress-record-00000%'
                    LIMIT 1
                    """
                ).fetchone()
                self.assertIsNotNone(deleted_row)
                connection.execute(
                    """
                    INSERT INTO catalog_search(
                        catalog_search, rowid, relative_path, content, ngrams
                    ) VALUES ('delete', ?, ?, ?, ?)
                    """,
                    deleted_row,
                )
                connection.commit()

            with closing(sqlite3.connect(database)) as connection:
                damaged_hits = connection.execute(
                    "SELECT count(*) FROM catalog_search "
                    "WHERE catalog_search MATCH ?",
                    ('"large-stress-record-00000"',),
                ).fetchone()[0]
            self.assertEqual(damaged_hits, 0)

            with Catalog(database, chunk_bytes=CHUNK_BYTES) as catalog:
                rebuilt_chunk_count = catalog.connection.execute(
                    "SELECT count(*) FROM catalog_chunks"
                ).fetchone()[0]
                rebuilt_search_count = catalog.connection.execute(
                    "SELECT count(*) FROM catalog_search"
                ).fetchone()[0]
                hits = catalog.search("large-stress-record-00000", limit=3)

            self.assertGreater(rebuilt_chunk_count, EXPECTED_FILE_COUNT)
            self.assertEqual(rebuilt_search_count, rebuilt_chunk_count)
            self.assertEqual(
                [hit.relative_path for hit in hits], ["large-file.txt"]
            )

    def test_writer_lock_contention_is_bounded_and_followup_index_is_consistent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root, home, env_file, _ = _write_stress_fixture(base)
            first = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            self._json_payload(first)

            changed_path = root / "alpha" / "doc-00.txt"
            changed_path.write_text(
                changed_path.read_text(encoding="utf-8")
                + "lock-contention-update-marker\n",
                encoding="utf-8",
            )

            with IndexLock(home / ".index.lock"):
                blocked = self._run_cli(
                    env_file, "index", "--json", timeout=QUERY_TIMEOUT_SECONDS
                )

            self.assertEqual(blocked.returncode, 2)
            self.assertEqual(blocked.stdout, "")
            self.assertIn("already running", blocked.stderr.casefold())

            resumed = self._run_cli(
                env_file, "index", "--json", timeout=INDEX_TIMEOUT_SECONDS
            )
            resumed_payload = self._json_payload(resumed)
            resumed_sync = resumed_payload["sync"]
            self.assertEqual(resumed_sync["added"], 0)
            self.assertEqual(resumed_sync["updated"], 1)
            self.assertEqual(resumed_sync["unchanged"], EXPECTED_INITIAL_RECORD_COUNT - 1)
            self.assertEqual(resumed_sync["removed"], 0)

            query = self._run_cli(
                env_file,
                "query",
                "lock-contention-update-marker",
                "--limit",
                "1",
                "--json",
                timeout=QUERY_TIMEOUT_SECONDS,
            )
            query_payload = self._json_payload(query)
            self.assertEqual(
                [result["relative_path"] for result in query_payload["results"]],
                ["alpha/doc-00.txt"],
            )
            entries, chunks, search_rows = self._catalog_counts(home / "index.sqlite3")
            self.assertEqual(entries, EXPECTED_INITIAL_RECORD_COUNT)
            self.assertEqual(chunks, search_rows)


if __name__ == "__main__":
    unittest.main()
