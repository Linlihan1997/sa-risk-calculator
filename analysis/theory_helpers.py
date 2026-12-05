"""Survey-weighted logistic regression helpers shared by 11 and 12."""
import numpy as np, pandas as pd, statsmodels.api as sm
from scipy import stats
from config import DERIVED
full = pd.read_csv(DERIVED / "yrbs_ideators_imputed_full.csv")
d_all = full.copy()
d_all["acq_count"] = d_all[["fighting_any", "sexual_dating_violence_any", "school_victim_any", "other_drug_any"]].sum(1)
d_all["acq_cat"] = d_all.acq_count.clip(upper=3).astype(int)
d_all["disinh_count"] = (d_all.early_onset_any + (d_all.nicotine_status == 2) + (d_all.alcohol_status == 2)
                         + (d_all.marijuana_status == 2) + (d_all.sexual_behavior == 2)).astype(int)
CATS = {"raceeth": ["White", "Black", "Hispanic", "Asian", "Other"], "nicotine_status": [0, 1, 2],
        "alcohol_status": [0, 1, 2], "marijuana_status": [0, 1, 2], "sexual_behavior": [0, 1, 2], "acq_cat": [0, 1, 2, 3]}


def design(d, terms):
    cols = {}
    for t in terms:
        if ":" in t:
            a, b = t.split(":"); cols[t] = d[a].astype(float) * d[b].astype(float)
        elif t in CATS:
            for lvl in CATS[t][1:]: cols[f"{t}={lvl}"] = (d[t].astype(str) == str(lvl)).astype(float)
        else:
            cols[t] = d[t].astype(float)
    X = pd.DataFrame(cols, index=d.index); X.insert(0, "const", 1.0); return X


def svy_logit(d, terms):
    X = design(d, terms); y = d.sa.astype(float).values; w = d.weight_pooled.values
    fit = sm.GLM(y, X, family=sm.families.Binomial(), freq_weights=w).fit()
    b = fit.params.values; p = 1 / (1 + np.exp(-X.values @ b))
    H = (X.values * (w * p * (1 - p))[:, None]).T @ X.values; Hinv = np.linalg.inv(H)
    U = pd.DataFrame(X.values * (w * (y - p))[:, None]); U["psu"] = d.psu_u.values; U["str"] = d.stratum_u.values
    Z = U.groupby(["str", "psu"]).sum(); meat = np.zeros((X.shape[1],) * 2); grand = Z.values.mean(0)
    for _, g in Z.groupby(level=0):
        e = g.values - (grand if len(g) == 1 else g.values.mean(0)); f = 1 if len(g) == 1 else len(g) / (len(g) - 1)
        meat += f * e.T @ e
    V = Hinv @ meat @ Hinv; dfree = d.psu_u.nunique() - d.stratum_u.nunique()
    return X, b, V, dfree, w


def or_table(X, b, V, dfree, keep=None):
    se = np.sqrt(np.diag(V)); tq = stats.t.ppf(.975, dfree)
    t = pd.DataFrame({"term": X.columns, "aOR": np.exp(b), "lo": np.exp(b - tq * se), "hi": np.exp(b + tq * se),
                      "p": 2 * stats.t.sf(np.abs(b / se), dfree)})
    return t if keep is None else t[t.term.str.startswith(tuple(keep))]


def margin(d, terms, b, V, w, setter):
    dd = setter(d.copy()); X = design(dd, terms).values; p = 1 / (1 + np.exp(-X @ b))
    g = (X * (w * p * (1 - p))[:, None]).sum(0) / w.sum(); return (w * p).sum() / w.sum(), g


