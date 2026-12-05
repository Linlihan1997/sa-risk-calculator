"""Adjusted prevalence of suicide attempt by number of painful and provocative experiences (PPEs), by suicide plan."""
import numpy as np, pandas as pd
from theory_helpers import d_all, svy_logit, margin, or_table
from config import RESULTS
OUT = RESULTS / "theory"
BASE = ["age", "grade", "female", "raceeth", "sexual_minority"]
d_all["acq0"], d_all["acq1"], d_all["acq2"], d_all["acq3"] = [(d_all.acq_cat == k).astype(int) for k in range(4)]
T = BASE + ["sad_hopeless", "bullying_count", "plan", "acq1", "acq2", "acq3", "weapon_any", "disinh_count",
            "plan:acq1", "plan:acq2", "plan:acq3", "plan:weapon_any", "plan:disinh_count"]
X, b, V, dfree, w = svy_logit(d_all, T)
rows = []
for pl in (0, 1):
    for k in range(4):
        def st(dd, pl=pl, k=k):
            return dd.assign(plan=pl, acq1=int(k == 1), acq2=int(k == 2), acq3=int(k == 3))
        m, g = margin(d_all, T, b, V, w, st); se = np.sqrt(g @ V @ g)
        rows.append({"plan": pl, "PPE": k, "n": int(((d_all.plan == pl) & (d_all.acq_cat == k)).sum()),
                     "prev": 100 * m, "lo": 100 * (m - 1.96 * se), "hi": 100 * (m + 1.96 * se)})
    for wv in (0, 1):
        m, g = margin(d_all, T, b, V, w, lambda dd, pl=pl, wv=wv: dd.assign(plan=pl, weapon_any=wv)); se = np.sqrt(g @ V @ g)
        rows.append({"plan": pl, "weapon": wv, "prev": 100 * m, "lo": 100 * (m - 1.96 * se), "hi": 100 * (m + 1.96 * se)})
pd.DataFrame(rows).round(1).to_csv(OUT / "ppe_by_plan_margins.csv", index=False)
print(pd.DataFrame(rows).round(1).to_string())
print(or_table(X, b, V, dfree, ["plan:"]).round(3).to_string())
