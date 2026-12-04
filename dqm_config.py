"""Plot definitions for matched-candidate GEN-SIM ntuples; no extra dependencies."""

import math


def response(row, energy="rawEnergy"):
    numerator, denominator = row[energy], row["eg_gen_energy"]
    if not (math.isfinite(numerator) and math.isfinite(denominator) and denominator > 0):
        return math.nan
    return numerator / denominator


PLOTS = [
    {"name": name, "bins": bins, "title": title,
     "value": lambda row, name=name: row[name]}
    for name, bins, title in [
        ("eg_gen_pt", (50, 0, 100), "Matched gen p_{T} [GeV]"),
        ("eg_gen_eta", (64, -3.2, 3.2), "Matched gen #eta"),
        ("eta", (64, -3.2, 3.2), "Supercluster #eta"),
        ("rawEnergy", (100, 0, 2000), "Raw energy [GeV]"),
        ("regressedEnergy", (100, 0, 2000), "Stored sc.energy() [GeV]"),
        ("phiWidth", (60, 0, 0.3), "#phi width"),
        ("rvar", (60, 0, 1.2), "rvar (region-specific definition)"),
        ("numberOfSubClusters", (101, -0.5, 100.5), "Number of subclusters"),
        ("clusterMaxDR", (60, 0, 0.6), "Maximum subcluster #DeltaR (999 is a sentinel)"),
        ("nrHitsThreshold", (100, 0, 100000), "Event rechits above 1 GeV (repeated per candidate)"),
    ]
] + [
    {"name": "raw_response", "bins": (90, 0, 3), "title": "E_{raw} / E_{gen}",
     "value": response},
    {"name": "stored_response", "bins": (90, 0, 3), "title": "Stored sc.energy() / E_{gen}",
     "value": lambda row: response(row, "regressedEnergy")},
    {"name": "raw_response_vs_gen_pt", "bins": (20, 0, 100),
     "title": "Matched gen p_{T} [GeV]", "value": lambda row: row["eg_gen_pt"],
     "profile": response},
    {"name": "raw_response_vs_abs_gen_eta", "bins": (32, 0, 3.2),
     "title": "Matched gen |#eta|", "value": lambda row: abs(row["eg_gen_eta"]),
     "profile": response},
]

CONFIG = {
    "trees": {"ECAL": "egRegDataEcalHLTV1", "HGCal": "egRegDataHGCALHLTV1"},
    "branches": ["rawEnergy", "regressedEnergy", "eta", "phiWidth", "rvar",
                 "numberOfSubClusters", "clusterMaxDR", "nrHitsThreshold",
                 "eg_gen_energy", "eg_gen_pt", "eg_gen_eta", "eg_gen_phi", "eg_gen_vz"],
    "checks": {
        "invalid_gen_energy": lambda row: not math.isfinite(row["eg_gen_energy"]) or row["eg_gen_energy"] <= 0,
        "nonpositive_raw_energy": lambda row: math.isfinite(row["rawEnergy"]) and row["rawEnergy"] <= 0,
        "clusterMaxDR_sentinel": lambda row: row["clusterMaxDR"] == 999,
    },
    "plots": PLOTS,
}
