"""Check orchestration without modifying source or migration data."""
import fcntl
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import run_pipeline


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(patch.object(run_pipeline, "LOGS_DIR", self.folder))

    def test_stops_on_first_failure(self):
        modules = ["migration.ingestion.bronze", "migration.quality.quality", "migration.silver.run", "migration.odoo.run"]
        for position, stage in enumerate(modules):
            with self.subTest(stage=stage), patch("run_pipeline.subprocess.run") as execute:
                execute.side_effect = [subprocess.CompletedProcess([], code)
                                       for code in [0] * position + [1]]
                self.assertEqual(run_pipeline.main(), 1)
                self.assertEqual([call.args[0][-1] for call in execute.call_args_list],
                                 modules[:position + 1])

    def test_second_runner_is_blocked(self):
        with (self.folder / "migration.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with patch("run_pipeline.subprocess.run") as execute:
                self.assertEqual(run_pipeline.main(), 1)
                execute.assert_not_called()
