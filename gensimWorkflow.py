"""GEN-SIM -> shared DIGI/L1/RAW -> one HLT ntuple per TICL variant."""

import argparse
import importlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess

DEFAULT_CONFIG = Path(__file__).with_name("gensim_config.py")


def check_cmssw(cfg):
    base = os.environ.get("CMSSW_BASE")
    if (not base or os.environ.get("CMSSW_VERSION") != cfg["cmssw"] or
            os.environ.get("SCRAM_ARCH") != cfg["scram_arch"]):
        raise ValueError(f"Run cmsenv in {cfg['cmssw']} ({cfg['scram_arch']}) first")
    for customise in cfg["digi_customise"] + cfg["hlt_customise"]:
        module, function = customise.rsplit(".", 1)
        try:
            getattr(importlib.import_module(module.replace("/", ".")), function)
        except (ImportError, AttributeError) as error:
            raise ValueError(f"Cannot load {customise} in {base}; run setup for this CMSSW area "
                             "from the framework directory") from error
    return Path(base).resolve() / "src"


def das_files(dataset):
    result = subprocess.run(
        ["dasgoclient", "--query", f"file dataset={dataset}", "--json"],
        check=True, text=True, capture_output=True,
    )
    files = {f["name"]: int(f["nevents"])
             for row in json.loads(result.stdout) for f in row.get("file", [])}
    if not files:
        raise ValueError(f"No files found for {dataset}")
    return sorted(files.items())


def chunks(files, size, total):
    if size <= 0 or total == 0 or total < -1:
        raise ValueError("events_per_job must be positive; total_events must be positive or -1")
    for name, events in files:
        for skip in range(0, events, size):
            count = min(size, events - skip, total if total > 0 else size)
            yield name, count, skip
            if total > 0:
                total -= count
                if total == 0:
                    return


def commands(cfg, filein, events, skip, seed, variants):
    common = ["--mc", "--no_exec", "--conditions", cfg["conditions"],
              "--geometry", cfg["geometry"], "--era", cfg["era"],
              "--eventcontent", "FEVTDEBUGHLT", "--datatier", "GEN-SIM-DIGI-RAW",
              "--nThreads", str(cfg["threads"]), "--nStreams", str(cfg["streams"])]
    digi = ["cmsDriver.py", "Phase2Digi", *common, "--step", cfg["digi_step"],
            "--processName", "DIGI", "--filein", filein, "--fileout", "file:digi.root",
            "--python_filename", "digi_cfg.py", "-n", str(events),
            "--customise", ",".join(cfg["digi_customise"]),
            "--customise_commands", f"process.source.skipEvents = cms.untracked.uint32({skip});"
            "from IOMC.RandomEngine.RandomServiceHelper import RandomNumberServiceHelper;import random;"
            "rng = RandomNumberServiceHelper(process.RandomNumberGeneratorService);"
            f"rng.insertSeeds(*random.Random({seed}).sample(range(1,900000000),rng.countSeeds()))"]
    if cfg["pileup"]:
        digi += ["--pileup", cfg["pileup"], "--pileup_input", cfg["pileup_input"]]
    result = [("digi", digi)]
    for version in variants:
        profile = cfg["variants"][version]
        custom = cfg["hlt_commands"] + [
            f"process.EGammaNtuples.pType = cms.string({cfg['particle']!r})",
            f"process.EGammaNtuples.scHGCalL1Seeded = cms.InputTag({profile['superclusters']!r})",
        ]
        hlt = ["cmsDriver.py", "Phase2", *common, "--step", cfg["hlt_step"],
               "--processName", "HLTX", "--filein", "file:digi.root",
               "--fileout", f"file:hlt_{version}.root", "--python_filename", f"hlt_{version}_cfg.py",
               "-n", "-1", "--customise", ",".join(cfg["hlt_customise"]),
               "--customise_commands", ";".join(custom)]
        if profile["modifiers"]:
            hlt += ["--procModifiers", ",".join(profile["modifiers"])]
        result.append((f"hlt_{version}", hlt))
    return result


def run(cfg, args):
    if not args.dry_run:
        check_cmssw(cfg)
    if args.filein:
        filein = args.filein
    elif args.dry_run:
        filein = "file:GEN_SIM.root"
    else:
        filein = das_files(args.sample_gensim or cfg["dataset"])[0][0]
    if filein.startswith("file:"):
        filein = "file:" + str(Path(filein[5:]).resolve())
    steps = commands(cfg, filein, args.n, args.skip, args.seed, args.ticl)
    if args.dry_run:
        for name, command in steps:
            print(shlex.join(command))
            print(f"cmsRun {name}_cfg.py")
            if name.startswith("hlt_"):
                print(f"mv output.root output_{name[4:]}.root")
        return
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    if any(work.glob("*.root")):
        raise ValueError(f"Use a fresh work directory; ROOT files already exist in {work}")
    for name, command in steps:
        subprocess.run(command, cwd=work, check=True)
        with (work / f"{name}.log").open("w") as log:
            subprocess.run(["cmsRun", f"{name}_cfg.py"], cwd=work, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        if name.startswith("hlt_"):
            (work / "output.root").rename(work / f"output_{name[4:]}.root")


def prepare_condor(cfg, args):
    if not args.output_dir or not args.proxy:
        raise ValueError("--condor requires --output_dir and --proxy")
    cmssw = check_cmssw(cfg)
    if args.cmssw_dir and Path(args.cmssw_dir).resolve() != cmssw:
        raise ValueError(f"--cmssw_dir must match the active CMSSW runtime: {cmssw}")
    if cmssw.name != "src" or cmssw.parent.name != cfg["cmssw"] or not cmssw.is_dir():
        raise ValueError(f"--cmssw_dir must point to {cfg['cmssw']}/src")
    if not Path(args.proxy).is_file():
        raise ValueError("--proxy must name an existing grid proxy")
    output = Path(args.output_dir).resolve()
    for version in args.ticl:
        (output / version).mkdir(parents=True, exist_ok=True)
    if args.file_list:
        files = []
        for line in Path(args.file_list).read_text().splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                name, events = line.split()
                files.append((name, int(events)))
    else:
        files = das_files(args.sample_gensim or cfg["dataset"])
    if len({name for name, _ in files}) != len(files) or any(events < 0 for _, events in files):
        raise ValueError("Input manifest must contain unique files and nonnegative event counts")
    rows = list(chunks(files, args.events_per_job, args.total_events))
    if not rows:
        raise ValueError("No events to submit")
    if args.seed + len(rows) >= 900000000:
        raise ValueError("Job seeds must be below 900000000")
    farm = Path(args.condor).resolve()
    farm.mkdir(parents=True, exist_ok=False)
    (farm / "logs").mkdir()
    shutil.copy2(__file__, farm / "gensimWorkflow.py")
    shutil.copy2(args.config, farm / "gensim_config.py")
    with (farm / "files.txt").open("w") as queue:
        for idx, (name, count, skip) in enumerate(rows):
            if any(c.isspace() for c in name):
                raise ValueError("Input filenames must not contain whitespace")
            queue.write(f"{name} {count} {skip} {idx} {args.seed + idx}\n")
    condor = cfg["condor"]
    worker = ["#!/bin/bash", "set -eo pipefail",
              'jobdir="${_CONDOR_SCRATCH_DIR:-$PWD}"',
              'cd "$jobdir"',
              'mkdir work',
              'trap \'tar -czf "$jobdir/diagnostics_$4.tar.gz" -C "$jobdir/work" --exclude="*.root" .\' EXIT',
              "source /cvmfs/cms.cern.ch/cmsset_default.sh",
              f"export SCRAM_ARCH={shlex.quote(cfg['scram_arch'])}",
              f"cd {shlex.quote(str(cmssw))}", 'eval "$(scram runtime -sh)"',
              'cd "$jobdir"',
              'python3 gensimWorkflow.py --config gensim_config.py --filein "$1" '
              '--n "$2" --skip "$3" --seed "$5" --work_dir work --ticl ' + " ".join(args.ticl)]
    for version in args.ticl:
        target = shlex.quote(condor["output_endpoint"].rstrip("/") + "/" + str(output / version))
        worker += [f'test -s work/output_{version}.root',
                   f'xrdcp --posc work/output_{version}.root {target}/output_"$4".root']
    (farm / "worker.sh").write_text("\n".join(worker) + "\n")
    (farm / "worker.sh").chmod(0o755)
    (farm / "condor.sub").write_text(f'''universe = vanilla
executable = worker.sh
arguments = $(file) $(events) $(skip) $(idx) $(seed)
should_transfer_files = YES
when_to_transfer_output = ON_EXIT
on_exit_hold = (ExitBySignal == True) || (ExitCode != 0)
transfer_input_files = gensimWorkflow.py,gensim_config.py
transfer_output_files = diagnostics_$(idx).tar.gz
transfer_output_remaps = "diagnostics_$(idx).tar.gz=logs/diagnostics_$(ClusterId).$(ProcId).tar.gz"
use_x509userproxy = True
x509userproxy = {Path(args.proxy).resolve()}
request_cpus = {cfg['threads']}
request_memory = {condor['memory_mb']}MB
request_disk = {condor['disk_mb']}MB
+JobFlavour = "{condor['flavour']}"
+DesiredOS = "{condor['desired_os']}"
output = logs/$(ClusterId).$(ProcId).out
error = logs/$(ClusterId).$(ProcId).err
log = logs/$(ClusterId).log
queue file,events,skip,idx,seed from files.txt
''')
    print(f"Prepared {len(rows)} paired jobs. Submit with: cd {shlex.quote(str(farm))} && condor_submit condor.sub")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--sample_gensim")
    parser.add_argument("--filein")
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--work_dir", default="gensim_output")
    parser.add_argument("--ticl", nargs="+", choices=["v4", "v5"], default=["v4", "v5"])
    parser.add_argument("--dry_run", action="store_true", help="Print commands without CMSSW or DAS")
    parser.add_argument("--condor", metavar="FARM", help="Prepare a new Condor farm; do not submit")
    parser.add_argument("--cmssw_dir", help="Shared, compiled CMSSW src directory "
                        "(default: active $CMSSW_BASE/src; must match)")
    parser.add_argument("--output_dir", help="Mounted shared output directory (e.g. /eos/user/...)")
    parser.add_argument("--proxy")
    parser.add_argument("--file_list", help="Optional offline manifest: filename nevents per line")
    parser.add_argument("--events_per_job", type=int, default=100)
    parser.add_argument("--total_events", type=int, default=-1)
    args = parser.parse_args(argv)
    cfg = runpy.run_path(str(args.config))["CONFIG"]
    if cfg["threads"] < 1 or cfg["streams"] < 1 or cfg["particle"] not in ("ele", "pho"):
        parser.error("Configure positive threads/streams and particle ele or pho")
    if args.n == 0 or args.n < -1 or args.skip < 0 or not 0 < args.seed < 900000000:
        parser.error("Use n > 0 or -1, skip >= 0 and 0 < seed < 900000000")
    if len(args.ticl) != len(set(args.ticl)):
        parser.error("Select each TICL variant only once")
    if args.condor and args.dry_run:
        parser.error("Use --file_list to prepare a Condor farm without DAS")
    if args.condor:
        prepare_condor(cfg, args)
    else:
        run(cfg, args)


if __name__ == "__main__":
    main()
