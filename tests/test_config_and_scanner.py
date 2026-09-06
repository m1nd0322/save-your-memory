import os
import tempfile
import unittest
from pathlib import Path

from save_your_memory.config import ConfigurationError, Settings
from save_your_memory.scanner import scan_tree


class SettingsTests(unittest.TestCase):
    def test_process_environment_overrides_dotenv_and_resolves_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            dotenv_root = base / "dotenv-root"
            process_root = base / "process-root"
            home = base / "wiki-home"
            dotenv_root.mkdir()
            process_root.mkdir()
            env_file = base / ".env"
            env_file.write_text(
                f'SAVE_YOUR_MEMORY_ROOT="{dotenv_root}"\n'
                "SAVE_YOUR_MEMORY_MAX_FILE_BYTES=123\n",
                encoding="utf-8",
            )

            settings = Settings.load(
                env={
                    "SAVE_YOUR_MEMORY_ROOT": str(process_root),
                    "SAVE_YOUR_MEMORY_HOME": str(home),
                    "SAVE_YOUR_MEMORY_MAX_FILE_BYTES": "456",
                },
                env_file=env_file,
            )

            self.assertEqual(settings.root, process_root.resolve())
            self.assertEqual(settings.home, home.resolve())
            self.assertEqual(settings.max_file_bytes, 456)

    def test_loads_exclusion_and_chunk_settings_from_env(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            home = base / "wiki-home"
            root.mkdir()
            settings = Settings.load(
                env={
                    "SAVE_YOUR_MEMORY_ROOT": str(root),
                    "SAVE_YOUR_MEMORY_HOME": str(home),
                    "SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORIES": "vendor, downloads",
                    "SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORY_GLOBS": "cache-*",
                    "SAVE_YOUR_MEMORY_EXCLUDED_EXTENSIONS": ".csv, .tsv",
                    "SAVE_YOUR_MEMORY_CHUNK_BYTES": "4096",
                },
                env_file=None,
            )

            self.assertIn("vendor", settings.excluded_directories)
            self.assertIn("downloads", settings.excluded_directories)
            self.assertIn("cache-*", settings.excluded_directory_globs)
            self.assertIn(".csv", settings.excluded_extensions)
            self.assertIn(".tsv", settings.excluded_extensions)
            self.assertEqual(settings.chunk_bytes, 4096)

    def test_directory_globs_exclude_downloaded_library_trees(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            root.mkdir()
            for directory in ("library.git", "cache-model"):
                child = root / directory
                child.mkdir()
                (child / "ignored.txt").write_text("ignored", encoding="utf-8")
            (root / "keep.md").write_text("keep", encoding="utf-8")
            settings = Settings.load(
                env={
                    "SAVE_YOUR_MEMORY_ROOT": str(root),
                    "SAVE_YOUR_MEMORY_EXCLUDED_DIRECTORY_GLOBS": "cache-*",
                },
                env_file=None,
            )

            paths = {entry.relative_path.as_posix() for entry in scan_tree(settings).entries}

            self.assertIn("keep.md", paths)
            self.assertNotIn("library.git", paths)
            self.assertNotIn("cache-model", paths)

    def test_missing_or_invalid_root_is_rejected(self) -> None:
        with self.assertRaisesRegex(ConfigurationError, "SAVE_YOUR_MEMORY_ROOT"):
            Settings.load(env={}, env_file=None)

        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "missing"
            with self.assertRaisesRegex(ConfigurationError, "does not exist"):
                Settings.load(
                    env={"SAVE_YOUR_MEMORY_ROOT": str(missing)}, env_file=None
                )

    def test_source_root_symlink_is_rejected_before_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            target = base / "actual-source"
            root_link = base / "source-link"
            target.mkdir()
            try:
                os.symlink(target, root_link, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symlinks unavailable: {exc}")

            with self.assertRaisesRegex(ConfigurationError, "symlink|reparse"):
                Settings.load(
                    env={
                        "SAVE_YOUR_MEMORY_ROOT": str(root_link),
                        "SAVE_YOUR_MEMORY_HOME": str(base / "home"),
                    },
                    env_file=None,
                )

    def test_output_home_cannot_equal_source_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ConfigurationError, "must differ"):
                Settings.load(
                    env={
                        "SAVE_YOUR_MEMORY_ROOT": str(root),
                        "SAVE_YOUR_MEMORY_HOME": str(root),
                    },
                    env_file=None,
                )

    def test_output_home_existing_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            home_file = base / "home-file"
            root.mkdir()
            home_file.write_text("not a directory", encoding="utf-8")

            with self.assertRaisesRegex(ConfigurationError, "home.*directory"):
                Settings.load(
                    env={
                        "SAVE_YOUR_MEMORY_ROOT": str(root),
                        "SAVE_YOUR_MEMORY_HOME": str(home_file),
                    },
                    env_file=None,
                )

    def test_output_home_symlink_is_rejected_before_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            home_target = base / "actual-home"
            home_link = base / "home-link"
            root.mkdir()
            home_target.mkdir()
            try:
                os.symlink(home_target, home_link, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symlinks unavailable: {exc}")

            with self.assertRaisesRegex(ConfigurationError, "symlink|reparse"):
                Settings.load(
                    env={
                        "SAVE_YOUR_MEMORY_ROOT": str(root),
                        "SAVE_YOUR_MEMORY_HOME": str(home_link),
                    },
                    env_file=None,
                )

    def test_output_home_unwritable_directory_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            home = base / "home"
            root.mkdir()
            home.mkdir()
            original_mode = home.stat().st_mode
            try:
                home.chmod(0o555)
                if os.access(home, os.W_OK):
                    self.skipTest("directory write permissions are not enforced")

                with self.assertRaisesRegex(ConfigurationError, "writable|write"):
                    Settings.load(
                        env={
                            "SAVE_YOUR_MEMORY_ROOT": str(root),
                            "SAVE_YOUR_MEMORY_HOME": str(home),
                        },
                        env_file=None,
                    )
            finally:
                home.chmod(original_mode)

    def test_missing_output_home_requires_a_writable_parent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            parent = base / "output"
            home = parent / "nested"
            root.mkdir()
            parent.mkdir()
            original_mode = parent.stat().st_mode
            try:
                parent.chmod(0o555)
                if os.access(parent, os.W_OK):
                    self.skipTest("directory write permissions are not enforced")

                with self.assertRaisesRegex(ConfigurationError, "writable|write"):
                    Settings.load(
                        env={
                            "SAVE_YOUR_MEMORY_ROOT": str(root),
                            "SAVE_YOUR_MEMORY_HOME": str(home),
                        },
                        env_file=None,
                    )
            finally:
                parent.chmod(original_mode)


class ScannerTests(unittest.TestCase):
    def test_scans_nested_directories_and_files_but_excludes_generated_trees(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            home = root / "generated"
            nested = root / "notes" / "deep"
            nested.mkdir(parents=True)
            home.mkdir()
            (root / "top.txt").write_text("top", encoding="utf-8")
            (nested / "detail.md").write_text("detail", encoding="utf-8")
            (home / "must-not-index.md").write_text("generated", encoding="utf-8")
            (root / ".git").mkdir()
            (root / ".git" / "config").write_text("secret", encoding="utf-8")
            for excluded in ("venv", "site-packages", "build", "dist", "downloads"):
                (root / excluded).mkdir()
                (root / excluded / "ignored.txt").write_text("ignored", encoding="utf-8")
            (root / "report.csv").write_text("id,value", encoding="utf-8")

            settings = Settings.load(
                env={
                    "SAVE_YOUR_MEMORY_ROOT": str(root),
                    "SAVE_YOUR_MEMORY_HOME": str(home),
                },
                env_file=None,
            )
            result = scan_tree(settings)
            paths = {entry.relative_path.as_posix(): entry.kind for entry in result.entries}

            self.assertEqual(paths["top.txt"], "file")
            self.assertEqual(paths["notes"], "directory")
            self.assertEqual(paths["notes/deep"], "directory")
            self.assertEqual(paths["notes/deep/detail.md"], "file")
            self.assertNotIn("generated", paths)
            self.assertNotIn(".git", paths)
            self.assertNotIn("venv", paths)
            self.assertNotIn("site-packages", paths)
            self.assertNotIn("build", paths)
            self.assertNotIn("dist", paths)
            self.assertNotIn("downloads", paths)
            self.assertNotIn("report.csv", paths)
            self.assertEqual(result.errors, ())

    def test_does_not_follow_directory_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            outside = base / "outside"
            root.mkdir()
            outside.mkdir()
            (outside / "outside.txt").write_text("outside", encoding="utf-8")
            link = root / "linked"
            try:
                os.symlink(outside, link, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symlinks unavailable: {exc}")

            settings = Settings.load(
                env={
                    "SAVE_YOUR_MEMORY_ROOT": str(root),
                    "SAVE_YOUR_MEMORY_HOME": str(base / "home"),
                },
                env_file=None,
            )
            result = scan_tree(settings)
            paths = {entry.relative_path.as_posix() for entry in result.entries}

            self.assertNotIn("linked/outside.txt", paths)

    def test_defensively_rejects_a_symlink_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            target = base / "actual-source"
            root_link = base / "source-link"
            target.mkdir()
            (target / "outside.txt").write_text("outside", encoding="utf-8")
            try:
                os.symlink(target, root_link, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symlinks unavailable: {exc}")

            settings = Settings(root=root_link, home=base / "home")
            result = scan_tree(settings)

            self.assertEqual(result.entries, ())
            self.assertTrue(
                any(
                    marker in error.casefold()
                    for error in result.errors
                    for marker in ("symlink", "reparse")
                )
            )


if __name__ == "__main__":
    unittest.main()
