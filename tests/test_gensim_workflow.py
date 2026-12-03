import contextlib
import copy
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from gensim_config import CONFIG
from gensimWorkflow import check_cmssw, chunks, commands, das_files, main


class GenSimTests(unittest.TestCase):
    def test_chunk_boundaries_and_limit(self):
        files = [("a.root", 205), ("b.root", 50)]
        self.assertEqual(list(chunks(files, 100, -1)), [
            ("a.root", 100, 0), ("a.root", 100, 100), ("a.root", 5, 200),
            ("b.root", 50, 0),
        ])
        self.assertEqual(list(chunks(files, 100, 207))[-1], ("b.root", 2, 0))
        with self.assertRaises(ValueError):
            list(chunks(files, 0, -1))

    def test_same_digi_input_and_distinct_hlt_variants(self):
        steps = commands(copy.deepcopy(CONFIG), "file:signal.root", 3, 7, 19, ["v4", "v5"])
        self.assertEqual([name for name, _ in steps], ["digi", "hlt_v4", "hlt_v5"])
        digi = steps[0][1]
        self.assertNotIn("HLT", digi[digi.index("--step") + 1])
        self.assertIn("uint32(7)", digi[digi.index("--customise_commands") + 1])
        self.assertIn("random.Random(19)", digi[digi.index("--customise_commands") + 1])
        self.assertNotIn("customisePhase2TTOn110", " ".join(digi))
        for version, (_, cmd) in zip(["v4", "v5"], steps[1:]):
            self.assertEqual(cmd[cmd.index("--filein") + 1], "file:digi.root")
            self.assertEqual(cmd[cmd.index("--processName") + 1], "HLTX")
            self.assertEqual(cmd[cmd.index("-n") + 1], "-1")
            self.assertEqual("--procModifiers" in cmd, version == "v5")
            custom = cmd[cmd.index("--customise_commands") + 1]
            self.assertIn(CONFIG["variants"][version]["superclusters"], custom)
            compile(custom, "customisation", "exec")

    def test_dry_run_does_not_query_das_or_execute(self):
        with patch("gensimWorkflow.subprocess.run") as run, contextlib.redirect_stdout(io.StringIO()) as out:
            main(["--dry_run"])
        run.assert_not_called()
        self.assertIn("ExtendedRun4D110", out.getvalue())
        self.assertIn("ticl_v5", out.getvalue())

    def test_das_json_and_errors(self):
        with patch("gensimWorkflow.subprocess.run") as run:
            run.return_value.stdout = '[{"file":[{"name":"/store/a.root","nevents":4}]}]'
            self.assertEqual(das_files("/sample/campaign/GEN-SIM"), [("/store/a.root", 4)])
            run.return_value.stdout = "[]"
            with self.assertRaises(ValueError):
                das_files("/sample/campaign/GEN-SIM")

    def test_runtime_checks_active_area_and_customisations(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "CMSSW_BASE": tmp, "CMSSW_VERSION": CONFIG["cmssw"],
            "SCRAM_ARCH": CONFIG["scram_arch"],
        }, clear=True), patch("gensimWorkflow.importlib.import_module") as load:
            self.assertEqual(check_cmssw(CONFIG), Path(tmp).resolve() / "src")
            load.assert_any_call("HLTrigger.Configuration.customizeHLTforEGamma")
            load.side_effect = ModuleNotFoundError("missing customisation")
            with self.assertRaisesRegex(ValueError, "Cannot load"):
                check_cmssw(CONFIG)
            for key in ("CMSSW_BASE", "CMSSW_VERSION", "SCRAM_ARCH"):
                with patch.dict(os.environ, {key: ""}):
                    with self.assertRaisesRegex(ValueError, "Run cmsenv"):
                        check_cmssw(CONFIG)

    def test_missing_customisation_stops_before_das_or_digi(self):
        with patch("gensimWorkflow.check_cmssw", side_effect=ValueError("missing customisation")), \
                patch("gensimWorkflow.das_files") as das, patch("gensimWorkflow.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "missing customisation"):
                main([])
            das.assert_not_called()
            run.assert_not_called()

    def test_failed_digi_stops_before_hlt(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gensimWorkflow.check_cmssw"):
            with patch("gensimWorkflow.subprocess.run") as run:
                run.side_effect = [None, subprocess.CalledProcessError(1, "cmsRun")]
                with self.assertRaises(subprocess.CalledProcessError):
                    main(["--filein", "file:signal.root", "--work_dir", tmp])
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.args[0], ["cmsRun", "digi_cfg.py"])

    def test_success_keeps_both_outputs_and_refuses_stale_work(self):
        with tempfile.TemporaryDirectory() as tmp, patch("gensimWorkflow.check_cmssw"):
            def execute(command, **kwargs):
                if command[0] == "cmsRun" and command[1].startswith("hlt_"):
                    (Path(kwargs["cwd"]) / "output.root").write_text(command[1])
            with patch("gensimWorkflow.subprocess.run", side_effect=execute):
                main(["--filein", "file:signal.root", "--work_dir", tmp])
                self.assertEqual((Path(tmp) / "output_v4.root").read_text(), "hlt_v4_cfg.py")
                self.assertEqual((Path(tmp) / "output_v5.root").read_text(), "hlt_v5_cfg.py")
                with self.assertRaises(ValueError):
                    main(["--filein", "file:signal.root", "--work_dir", tmp])

    @patch("gensimWorkflow.check_cmssw")
    def test_condor_offline_manifest(self, runtime):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cmssw = base / CONFIG["cmssw"] / "src"
            cmssw.mkdir(parents=True)
            runtime.return_value = cmssw.resolve()
            proxy = base / "proxy"
            proxy.touch()
            manifest = base / "inputs.txt"
            manifest.write_text("/store/a.root 205\n")
            farm = base / "farm"
            args = ["--condor", str(farm), "--cmssw_dir", str(cmssw),
                    "--output_dir", str(base / "output"), "--proxy", str(proxy),
                    "--file_list", str(manifest), "--total_events", "201"]
            with patch("gensimWorkflow.das_files") as das, contextlib.redirect_stdout(io.StringIO()):
                main(args)
                das.assert_not_called()
            self.assertEqual((farm / "files.txt").read_text().splitlines()[-1],
                             "/store/a.root 1 200 2 3")
            worker = (farm / "worker.sh").read_text()
            self.assertIn("set -eo pipefail", worker)
            self.assertIn(f"cd {cmssw.resolve()}", worker)
            self.assertIn("--ticl v4 v5", worker)
            self.assertNotIn("xrdcp -f", worker)
            self.assertIn("transfer_output_remaps", (farm / "condor.sub").read_text())
            subprocess.run(["bash", "-n", str(farm / "worker.sh")], check=True)
            with self.assertRaises(FileExistsError), contextlib.redirect_stdout(io.StringIO()):
                main(args)
            with self.assertRaisesRegex(ValueError, "must match the active CMSSW"):
                main(args + ["--cmssw_dir", str(base / "other" / CONFIG["cmssw"] / "src")])
            default_args = args.copy()
            index = default_args.index("--cmssw_dir")
            del default_args[index:index + 2]
            with contextlib.redirect_stdout(io.StringIO()):
                main(default_args + ["--condor", str(base / "farm_default")])
            self.assertIn(f"cd {cmssw.resolve()}", (base / "farm_default" / "worker.sh").read_text())


if __name__ == "__main__":
    unittest.main()
