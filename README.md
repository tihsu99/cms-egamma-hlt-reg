# cms-egamma-hlt-reg

This repo provides tools to setup and run the phase2 egamma regression for Spring24 samples.
For GEN-SIM input and a paired TICL v4/v5 production, use the isolated workflow below.
The older Spring24 MiniAOD scripts remain available further down.

### GEN-SIM to TICL v4 and v5

The starting sample is
`/DoubleElectron_FlatPt-1To100-gun/Phase2Spring24GS-140X_mcRun4_realistic_v4-v1/GEN-SIM`.
The chain is `GEN-SIM -> DIGI/L1TrackTrigger/L1/RAW -> L1P2GT/HLT/ntuples`.
Each job runs digitisation once and feeds the same `digi.root` to both HLT variants.
No offline RECO or PAT is needed for these HLT regression trees; changing a data-tier
label alone would not produce MiniAOD.

Use **CMSSW_16_1_0_pre2**, **el9_amd64_gcc13**, **ExtendedRun4D110**,
**Phase2C17I13M9**, and **auto:phase2_realistic_T35** as the source-checked starting point.
The dataset's `140X` tag describes its production, not the conditions to copy blindly
into a newer reconstruction release. Do not use the old GEN-SIM example's D121 geometry.
Both signal and minimum-bias pileup inputs must match the Spring24 geometry.

These choices follow the [CMS Spring24/L1 instructions](https://twiki.cern.ch/twiki/bin/view/CMSPublic/SWGuideL1TPhase2Instructions)
and the [16_1_0_pre2 D110 and TICL workflows](https://github.com/cms-sw/cmssw/blob/CMSSW_16_1_0_pre2/Configuration/PyReleaseValidation/python/upgradeWorkflowComponents.py).
In this release, v4 uses the baseline HLT configuration; v5 uses `--procModifiers ticl_v5`.
The latter enables PFN trackster inference and DNN superclustering, as defined in the
[HLT trackster producer](https://github.com/cms-sw/cmssw/blob/CMSSW_16_1_0_pre2/HLTrigger/Configuration/python/HLT_75e33/modules/hltTiclTrackstersCLUE3DHigh_cfi.py)
and [superclustering sequence](https://github.com/cms-sw/cmssw/blob/CMSSW_16_1_0_pre2/HLTrigger/Configuration/python/HLT_75e33/sequences/HLTHgcalTiclPFClusteringForEgammaUnseededSequence_cfi.py).
This is a configuration/source check, **not a validated production release/input combination**.

All campaign and site choices are isolated in `gensim_config.py`, with no extra Python
dependency. Copy it and pass `--config /absolute/path/my_config.py` to change the campaign,
pileup, conditions, particle type, resources or EOS endpoint. This is an executable Python
configuration, so only load files you trust. The default uses PU200 and one thread/stream.

#### Ntuplizer prerequisite

The [upstream ntuplizer at 7c361842](https://github.com/mnmat/EGammaNtuples/tree/7c3618429387634914f699811913e75c69e6e4d1)
reads an old sorted HGCal rechit collection and opens/closes a ROOT file itself.
Fresh HLT rechits in 16_1 are `HGCRecHitCollection` (a vector). The companion
`patches/EGammaNtuples-gensim.patch` updates that type and HLT input tag, gives ROOT file
ownership to `TFileService`, preserves top-level tree names, and adds `fillLegacyTree`.
It also updates the two upstream test sources to include `catch2/catch_all.hpp`, as used
by CMSSW_16_1_0_pre2; their existing BuildFile already declares the `catch2` dependency.
The new workflow sets that option false: the diagnostic `egHLTRun3Tree` relies on extra
products and positional two-particle assumptions; the matched ECAL/HGCal HLT trees remain
active. Their HGCal hit map is filled independently of the diagnostic tree.

Activate an existing CMSSW area, then run setup from the `cms-egamma-hlt-reg` directory.
`setWorkflow.sh` installs into the active `$CMSSW_BASE/src`; it never calls `cmsrel`.
It checks the release and architecture against `gensim_config.py`, installs the HLT
customisation if missing, applies the companion patch and compiles the packages.
For GEN-SIM ntuple production, use `--ntuples-only` to skip the legacy trainer clone
and build. A checkout, patch or CMSSW build failure still stops setup.
If `src/.git` is missing, setup runs `git cms-init --upstream-only` in a temporary
empty directory and installs the resulting Git metadata without replacing existing
source files. The temporary directory is removed; no new CMSSW release is created.

```bash
export REG_WORKFLOW="$PWD"
export CMSSW_AREA=/absolute/path/to/CMSSW_16_1_0_pre2
source /cvmfs/cms.cern.ch/cmsset_default.sh
export SCRAM_ARCH=el9_amd64_gcc13
cd "$CMSSW_AREA/src"
cmsenv
cd "$REG_WORKFLOW"
source setWorkflow.sh --ntuples-only
```

If setup fails, inspect the error before continuing. Do not append `|| exit 1` in an
interactive login shell: it would log you out of lxplus.
Omitting `--ntuples-only` retains the full legacy setup, including trainer builds.
That trainer needs separate ROOT compatibility work (for example, its `fwdIterator()`
call does not compile with the ROOT 6.36 environment); the GEN-SIM runner does not use it.

Choose one existing area explicitly, even if several have the same release name.
Setup can be repeated: existing clones and an already applied patch are reused. An
EGammaNtuples checkout at a different revision, or a conflicting/partial patch, stops
setup for inspection instead of resetting local changes. Successful setup returns to
the framework directory. Keep old nested areas in place while jobs may still use them.
The companion patch requires modern HLT rechits and `TFileService`; it is intended for
this CMSSW baseline, not for processing old offline rechit collections unchanged.
It addresses ROOT ownership in the plugin but does **not** establish the cause of a
previous `TList::Clear`/`WriteStreamerInfo` crash. A nonzero `cmsRun` exit stops the chain;
its output must not be reused.

#### Local preparation and smoke test

```bash
# No DAS, CMSSW execution, or dataset access:
python3 runWorkflow.py --gen_sim --dry_run

# Run at CERN after cmsenv and proxy setup; uses the first DAS file by default:
voms-proxy-init --voms cms --valid 168:00
python3 runWorkflow.py --gen_sim --n 20 --work_dir gensim_test
# Or supply --filein root://.../file.root; select --ticl v4 or --ticl v5 if needed.
```

Use a fresh work directory. Outputs are `output_v4.root` and `output_v5.root`, alongside
the generated configurations, logs and intermediate EDM files. HLT uses process `HLTX`.
The D110 `customisePhase2TTOn110` workaround is for reading previously persisted digi
aliases; it is deliberately absent from fresh in-process digitisation.

#### Condor production

This follows EGamma-Workflow's shared CMSSW runtime, worker scratch directory and EOS
stage-out pattern. The small dedicated entry point adds exact event slicing, one shared
DIGI step per pair, deterministic independent job seeds, failure propagation, unique
diagnostics and non-overwriting stage-out. It does not submit automatically.
The runner defaults to at most 100 events per job; each input file's last job may be
smaller. Both example configurations request `workday`, 12000 MB memory and 40000 MB disk.

```bash
export X509_USER_PROXY="$HOME/.gridProxy"
voms-proxy-init --voms cms --valid 168:00 --out "$X509_USER_PROXY"
python3 runWorkflow.py --gen_sim \
  --condor Farm_GenSim \
  --cmssw_dir "$CMSSW_BASE/src" \
  --proxy "$X509_USER_PROXY" \
  --output_dir /eos/cms/store/group/YOUR_GROUP/USERNAME/egamma_gensim \
  --events_per_job 100 --total_events 1000
cd Farm_GenSim
condor_submit condor.sub
```

Replace the EOS path; it must be mounted on the submit host so the output directories
can be created. The default stage-out endpoint is `root://eoscms.cern.ch/`; change it
for user EOS or another site. CMSSW must be compiled and visible on worker nodes.
The farm uses the active `$CMSSW_BASE/src` by default. If supplied, `--cmssw_dir` must
resolve to that same path. Preparation checks the configured release, architecture and
customisation imports before querying DAS or creating output directories; local runs
make the same checks before DIGI. The worker activates the recorded absolute CMSSW path
itself, so it does not require an inherited `CMSSW_BASE`.
Use a small pilot to measure memory/disk/runtime before increasing the configuration's
Condor resources. Jobs that fail are held. Each job returns a diagnostics archive,
including failed-stage logs, under `Farm_GenSim/logs/`; ROOT intermediates stay in scratch.
Final files are `v4/output_INDEX.root` and `v5/output_INDEX.root` under the output directory.
If stage-out partly succeeds, inspect/remove the incomplete pair before retrying; files
are not overwritten automatically.

For preparation without DAS (still requiring the configured CMSSW runtime), pass
`--file_list inputs.txt`, containing one
`/store/path/file.root NEVENTS` pair per line. The farm snapshots the runner and config;
create a new farm after changing them. Keep the shared CMSSW build unchanged during a run.
Do not feed this GEN-SIM path through the legacy `fillQueue_GenSim.py`/`setup_htcondor.py` pair.

To test the farm's worker locally, set `FARM` to its absolute path and run:

```bash
export TESTDIR="$(mktemp -d "/tmp/${USER}_worker_test_XXXXXX")"
printf 'TESTDIR=%s\n' "$TESTDIR"
(
  set -eo pipefail
  cp "$FARM/gensimWorkflow.py" "$FARM/gensim_config.py" "$TESTDIR/"
  # Disable only EOS uploads in this temporary worker copy.
  sed '/^xrdcp /d' "$FARM/worker.sh" > "$TESTDIR/worker.sh"
  read -r INPUT EVENTS SKIP INDEX SEED < "$FARM/files.txt"
  NTEST=20
  if [ "$EVENTS" -lt "$NTEST" ]; then NTEST="$EVENTS"; fi
  cd "$TESTDIR"
  export _CONDOR_SCRATCH_DIR="$TESTDIR"
  bash -x ./worker.sh "$INPUT" "$NTEST" "$SKIP" "$INDEX" "$SEED" 2>&1 | tee worker.log
)
LOCAL_RC=$?
printf 'Exit code: %s\nResults: %s\n' "$LOCAL_RC" "$TESTDIR"
```

Each test needs a new scratch directory. This exercises the worker's own environment
setup and DIGI/HLT v4/v5 chain. It does not test EOS upload or Condor scheduling/resources.
Inspect `work/digi.log`, `work/hlt_v4.log` and `work/hlt_v5.log`; require exit code zero
and valid `work/output_v4.root` and `work/output_v5.root` before submitting the farm.

To estimate production resources using the same paired v4/v5 worker, run two event
counts from a production farm (not a 20-event smoke-test farm):

```bash
bash benchmark_egamma_worker.sh "$FARM" 50 100
# Optional fourth argument: zero-based job row in files.txt (default: 0).
```

Run on lxplus/Linux with a valid `X509_USER_PROXY`. The worker activates its recorded
CMSSW area. Each measurement uses fresh local scratch and disables EOS uploads only
in a temporary worker copy. The script retains logs and `measurements.tsv`, and writes
`estimate.txt` for the selected job's actual event count. Time and final disk usage are
approximate projections; reported RSS is measured, not extrapolated. Cache effects,
input variation and worker hardware can change runtime; final disk usage is not peak
usage. A failed worker stops the benchmark without an estimate.

#### Photon samples

Use `--config gensim_photon_config.py` for
`/DoublePhoton_FlatPt-1To100-gun/Phase2Spring24GS-140X_mcRun4_realistic_v4-v1/GEN-SIM`.
This standalone configuration sets both the dataset and `particle: pho`; overriding
`--sample_gensim` alone does not change the ntuplizer's gen-particle selection.
It uses the same CMSSW build, pileup and TICL variants as the electron configuration.

```bash
python3 runWorkflow.py --gen_sim --config gensim_photon_config.py --ticl v4 v5 --dry_run
python3 runWorkflow.py --gen_sim --config gensim_photon_config.py --ticl v4 v5 --n 20 --work_dir photon_test
python3 runWorkflow.py --gen_sim --config gensim_photon_config.py --ticl v4 v5 \
  --condor Farm_Photon --cmssw_dir "$CMSSW_BASE/src" --proxy "$X509_USER_PROXY" \
  --output_dir /eos/cms/store/group/YOUR_GROUP/USERNAME/egamma_gensim/photon \
  --events_per_job 100 --total_events 1000
```

Check the photon smoke-test output before submitting the farm. Use separate farm and
output directories for electrons and photons. Keep the photon configuration standalone:
the farm copies it as `gensim_config.py`, so it must not import the electron configuration.

#### Checks and training handoff

For a quick DQM snapshot while jobs are still running, use PyROOT after `cmsenv`:

```bash
python3 plot_ntuple_dqm.py \
  --input-dir /eos/cms/store/group/YOUR_GROUP/USERNAME/egamma_gensim/electron \
  --output-dir DQM_Electron_$(date +%Y%m%d_%H%M%S) --max-files 100
```

Run separately for photons. The script reads the lowest-index matching
`v4/output_INDEX.root` and `v5/output_INDEX.root` pairs; no merge is needed.
`--max-files` limits the number of job pairs inspected (`-1` means all). Unpaired
files are reported, and a corrupt file or missing tree/branch excludes both files
of that pair. An empty tree is recorded with zero entries, not treated as corruption.
Use a new output directory for each snapshot. Outputs are PNG/PDF overlays,
`histograms.root`, and `summary.json` with the exact files used, rejected pairs,
per-tree candidate counts, non-finite values, and histogram underflow/overflow counts.
The plot configuration is copied into the output directory for the snapshot.
Bins, branches and checks are isolated in `dqm_config.py`; use `--config` for a trusted
custom Python configuration. No extra plotting packages are required beyond PyROOT.

These are raw matched-supercluster counts, not event counts or reconstruction
efficiencies; unmatched truth is absent, and v4/v5 candidates are not matched row by
row. The default plots include `rawEnergy / eg_gen_energy`, stored energy response,
features, and mean raw response versus matched gen pT and |eta|. Profiles include
finite response tails outside the 1D display range; non-finite values and invalid
gen-energy denominators are counted and excluded only from affected plots.
At the pinned ntuplizer revision, `regressedEnergy` stores `sc.energy()`, not a new
trained prediction; `clusterMaxDR=999` is a sentinel and appears in overflow;
`nrHitsThreshold` is the event total repeated per candidate. ECAL and HGCal `rvar`
have different definitions. This is ntuple monitoring, not a CMS DQM EDM file or
confirmation of Condor exit status. An early completion snapshot may be biased.

```bash
python3 -m unittest discover -s tests -v
python3 htcondor_sample_production/merge.py --work_dir /eos/cms/store/group/YOUR_GROUP/USERNAME/egamma_gensim/v4
python3 htcondor_sample_production/merge.py --work_dir /eos/cms/store/group/YOUR_GROUP/USERNAME/egamma_gensim/v5
```

Only merge after confirming both members of every job pair completed successfully.
Inspect ROOT readability, the entries/finite features of `egRegDataEcalHLTV1` and
`egRegDataHGCALHLTV1`, and the generated supercluster InputTags before a large production.
These software checks do not validate physics performance or Spring24 schema compatibility.
The GEN-SIM entry point stops at ntuples; it does not run the legacy dummy train/test copy.
The trainer branch currently selected by `setWorkflow.sh` names `egRegDataHGCALV1`, whereas
the active ntuplizer fills `egRegDataHGCALHLTV1`. Align the trainer's tree and feature list
in a separate training change before using the new samples. Keep v4 and v5 samples separate
and use the same job/file partition for their train/test split.

### Legacy Spring24 MiniAOD workflow

Before starting, make sure to set your preferred working directory in:
- `run_workflow.py`
- `setup_htcondor.py``
- `merge.py`
 

### Setup Environment

Activate the existing CMSSW area as described in [Ntuplizer prerequisite](#ntuplizer-prerequisite)
before sourcing setup from the framework directory.

```
source setWorkflow.sh
```

### Test workflow

Running the following will go through the entire workflow, rerunning the HLT and running the regression on 20 samples. Make sure this works before moving on to larger sample productions

```
python3 runWorkflow.py
```

### Large sample production using HTCondor

#### Setup HTCondor

The following will setup the scripts necessary to rerun the hlt menu on htcondor. It will take the files produced in the previous step and reformat them to input larger datasets. It does this by adding input arguments to the config files, i.e. 'evts'(number of events to process by single node),'skip' (from which event to start processing for single node),'ptype' (type of gen particle that created the SC), and 'file'. 

```
cd htcondor_sample_production/
python3 setup_htcondor.py
```

The input variables mentioned above are provided with the help of a queue. To create the queue, use:

```
python3 fillQueue_Spring24.py
```
Move the queue into the folder containing the htcondor scripts, "Spring24" when following this tutorial.

```
mv files.txt Spring24
```

#### Run HTCondor

To run the htcondor, you must make the grid proxy available to the computing nodes. Otherwise you cannot access files via xrootd. Do the following before running htcondor scripts.

```
export X509_USER_PROXY=~/.gridProxy
voms-proxy-init --rfc --voms cms -valid 192:00
```

Finally, you can send the jobs to htcondor via:

```
cd Spring24
condor_submit condor.sub
```

Make sure that the settings in the condor.sub file are appropriate with respect to duration, how many jobs you want to start simultaneously etc. It is recommended to start with a low event and file count, i.e. 1 file and a couple of events only, and test htcondor using the `espresso` setting for duration to limit computing resources.

#### Prepare output files for BDT

To prepare the output data as input to the BDT, merge the individual files into a training and test sample, using:

```
python3 merge.py
```

#### Apply regression only

The BDT can be trained on the samples using

```
python3 run_Workflow --reg_only
``` 
