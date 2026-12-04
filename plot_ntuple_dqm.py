"""Monitor completed v4/v5 ntuple pairs in a mounted EOS or local directory."""

import argparse
import json
import math
from pathlib import Path
import re
import runpy
import shutil

VERSIONS = ("v4", "v5")


def discover(directory):
    files = {}
    for path in directory.glob("output_*.root"):
        match = re.fullmatch(r"output_(\d+)\.root", path.name)
        if match:
            index = int(match[1])
            if index in files:
                raise ValueError(f"Duplicate job index {index} in {directory}")
            files[index] = path
    return files


def read_file(root, path, cfg):
    source = root.TFile.Open(str(path), "READ")
    if not source or source.IsZombie():
        if source:
            source.Close()
        raise OSError(f"Cannot open ROOT file: {path}")
    try:
        if source.TestBit(root.TFile.kRecovered):
            raise OSError(f"Recovered/incomplete ROOT file: {path}")
        rows = {}
        for region, name in cfg["trees"].items():
            tree = source.Get(name)
            if not tree or not tree.InheritsFrom("TTree"):
                raise ValueError(f"Missing tree {name} in {path}")
            tree.SetBranchStatus("*", 0)
            for branch in cfg["branches"]:
                leaf = tree.GetLeaf(branch)
                if not leaf or leaf.GetLenStatic() != 1 or leaf.GetLeafCount():
                    raise ValueError(f"Missing/non-scalar branch {name}/{branch} in {path}")
                tree.SetBranchStatus(branch, 1)
            rows[region] = []
            for index in range(tree.GetEntries()):
                if tree.GetEntry(index) <= 0:
                    raise OSError(f"Unreadable entry {index} in {path}:{name}")
                rows[region].append({branch: float(getattr(tree, branch)) for branch in cfg["branches"]})
        return rows
    finally:
        source.Close()


def make_histograms(root, cfg):
    histograms, stats = {}, {}
    for region in cfg["trees"]:
        histograms[region], stats[region] = {}, {}
        for version in VERSIONS:
            histograms[region][version] = {}
            stats[region][version] = {
                "entries": 0, "nonfinite_branches": dict.fromkeys(cfg["branches"], 0),
                "checks": dict.fromkeys(cfg["checks"], 0), "plots": {},
            }
            for spec in cfg["plots"]:
                name = spec["name"]
                cls = root.TProfile if "profile" in spec else root.TH1D
                hist = cls(f"{region}_{version}_{name}", "", *spec["bins"])
                hist.SetDirectory(0)
                histograms[region][version][name] = hist
                stats[region][version]["plots"][name] = dict.fromkeys(
                    ("filled", "invalid", "underflow", "overflow"), 0)
    return histograms, stats


def fill(rows, histograms, stats, cfg):
    for region, candidates in rows.items():
        item = stats[region]
        item["entries"] += len(candidates)
        for row in candidates:
            for branch, value in row.items():
                item["nonfinite_branches"][branch] += int(not math.isfinite(value))
            for name, check in cfg["checks"].items():
                item["checks"][name] += int(check(row))
            for spec in cfg["plots"]:
                values = [spec["value"](row)]
                if "profile" in spec:
                    values.append(spec["profile"](row))
                counts = item["plots"][spec["name"]]
                if not all(math.isfinite(value) for value in values):
                    counts["invalid"] += 1
                    continue
                counts["filled"] += 1
                counts["underflow"] += int(values[0] < spec["bins"][1])
                counts["overflow"] += int(values[0] >= spec["bins"][2])
                histograms[region][spec["name"]].Fill(*values)


def draw(root, histograms, cfg, output, label):
    root.gStyle.SetOptStat(0)
    root.gStyle.SetTitleFont(42, "XYZ")
    root.gStyle.SetLabelFont(42, "XYZ")
    target = root.TFile.Open(str(output / "histograms.root"), "RECREATE")
    if not target or target.IsZombie():
        raise OSError("Cannot create histograms.root")
    try:
        for region in cfg["trees"]:
            for spec in cfg["plots"]:
                canvas = root.TCanvas("dqm_canvas", "", 900, 700)
                canvas.SetLeftMargin(0.14)
                canvas.SetBottomMargin(0.14)
                legend = root.TLegend(0.62, 0.74, 0.88, 0.88)
                legend.SetBorderSize(0)
                legend.SetFillStyle(0)
                pair = [histograms[region][v][spec["name"]] for v in VERSIONS]
                heights = [h.GetBinContent(i) + h.GetBinError(i)
                           for h in pair for i in range(1, h.GetNbinsX() + 1)]
                lows = [h.GetBinContent(i) - h.GetBinError(i)
                        for h in pair for i in range(1, h.GetNbinsX() + 1)] if "profile" in spec else [0]
                for index, (version, hist) in enumerate(zip(VERSIONS, pair)):
                    hist.SetTitle(f";{spec['title']};" + (
                        "Mean E_{raw} / E_{gen}" if "profile" in spec else "Matched candidates / bin"))
                    hist.SetLineColor((root.kBlue + 1, root.kRed + 1)[index])
                    hist.SetMarkerColor(hist.GetLineColor())
                    hist.SetMarkerStyle(20 + index)
                    hist.SetLineWidth(2)
                    hist.SetMinimum(min(0, min(lows) * 1.2))
                    hist.SetMaximum(max(1, max(heights) * 1.3))
                    hist.Draw(("E1" if "profile" in spec else "HIST") + (" SAME" if index else ""))
                    legend.AddEntry(hist, f"TICL {version} (N={int(hist.GetEntries())})", "lp")
                    target.WriteObject(hist, hist.GetName())
                legend.Draw()
                text = root.TLatex()
                text.SetNDC()
                text.SetTextFont(42)
                text.SetTextSize(0.035)
                text.DrawLatex(0.14, 0.94, f"{label}: {region}")
                text.SetTextSize(0.025)
                text.DrawLatex(0.14, 0.035, "Same job pairs; matched-candidate monitoring, not efficiency")
                for suffix in ("png", "pdf"):
                    canvas.SaveAs(str(output / f"{region}_{spec['name']}.{suffix}"))
                canvas.Close()
    finally:
        target.Close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True, help="Parent of v4/ and v5/; EOS must be mounted")
    parser.add_argument("--output-dir", type=Path, required=True, help="New local plot directory")
    parser.add_argument("--max-files", type=int, default=100, help="Maximum paired jobs to inspect; -1 means all")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("dqm_config.py"))
    parser.add_argument("--label", help="Plot label; defaults to the input directory name")
    args = parser.parse_args(argv)
    if args.max_files == 0 or args.max_files < -1:
        parser.error("--max-files must be positive or -1")
    cfg = runpy.run_path(str(args.config))["CONFIG"]
    for version in VERSIONS:
        if not (args.input_dir / version).is_dir():
            parser.error(f"Missing directory: {args.input_dir / version}")
    files = {v: discover(args.input_dir / v) for v in VERSIONS}
    common = sorted(files["v4"].keys() & files["v5"].keys())
    if not common:
        parser.error("No matching output_INDEX.root pairs found")
    selected = common if args.max_files == -1 else common[:args.max_files]
    import ROOT
    ROOT.gROOT.SetBatch(True)
    histograms, stats = make_histograms(ROOT, cfg)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(args.config, args.output_dir / "dqm_config.py")
    report = {
        "input_dir": str(args.input_dir.resolve()), "config": str(args.config.resolve()),
        "normalization": "raw matched-candidate counts, not event counts or efficiency",
        "common_pairs_found": len(common), "considered_indices": selected,
        "missing_v4": sorted(files["v5"].keys() - files["v4"].keys()),
        "missing_v5": sorted(files["v4"].keys() - files["v5"].keys()),
        "accepted_pairs": [], "rejected_pairs": [], "trees": stats,
    }
    for index in selected:
        try:
            # Buffer one job pair so a read failure cannot leave unmatched v4/v5 statistics.
            rows = {v: read_file(ROOT, files[v][index], cfg) for v in VERSIONS}
        except (OSError, ValueError, RuntimeError) as error:
            report["rejected_pairs"].append({"index": index, "reason": str(error)})
            print(f"Rejected pair {index}: {error}", flush=True)
            continue
        for version in VERSIONS:
            fill(rows[version], {r: histograms[r][version] for r in cfg["trees"]},
                 {r: stats[r][version] for r in cfg["trees"]}, cfg)
        report["accepted_pairs"].append({"index": index, **{v: str(files[v][index]) for v in VERSIONS}})
        print(f"Read pair {index} ({len(report['accepted_pairs'])}/{len(selected)})", flush=True)
    (args.output_dir / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    if not report["accepted_pairs"]:
        raise RuntimeError(f"No readable pairs; inspect {args.output_dir / 'summary.json'}")
    draw(ROOT, histograms, cfg, args.output_dir, args.label or args.input_dir.name)
    for region in cfg["trees"]:
        for version in VERSIONS:
            item = stats[region][version]
            bad = {k: n for k, n in item["nonfinite_branches"].items() if n}
            print(f"{region}/{version}: entries={item['entries']}, nonfinite={bad}, checks={item['checks']}")
    print(f"Accepted {len(report['accepted_pairs'])} pairs; rejected {len(report['rejected_pairs'])}. "
          f"Unpaired: v4-only={len(report['missing_v5'])}, v5-only={len(report['missing_v4'])}.")
    print(f"PNG, PDF, histograms.root and summary.json: {args.output_dir}")


if __name__ == "__main__":
    main()
