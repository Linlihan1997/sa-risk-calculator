"""Theory-informed analyses (ideation-to-action framework) among adolescents with serious suicidal ideation.

Uses the same 70/30 split (seed 20) and training-set imputation as the main analysis.
Domains were specified a priori from the three-step theory and the interpersonal theory of suicide (see DOMAINS).

Outputs (results/theory/):
  domain_increments.csv      nested logistic models: test AUC, Brier, delta AUC (paired bootstrap CI, DeLong p)
  domain_leave_one_out.csv   theory model minus each domain
  domain_shap.csv            domain-level SHAP of the final 18-predictor model (test set)
  plan_strata.csv            prediction and survey-weighted ORs separately among ideators with and without a plan
  interaction.csv            plan x capability interactions (multiplicative and additive scales)
  ppe_gradient.csv           cumulative painful and provocative experiences: adjusted ORs and predictive margins
  heuristics.csv             structured screening rules vs model (test set)
  additivity.csv             additive vs interaction-permitting models (test set)
  subgroups.csv              discrimination and calibration by sex, race and ethnicity, sexual identity
  temporal.csv               sensitivity analysis with indicators that can precede the past-year attempt
"""
import json, warnings
import numpy as np, pandas as pd, statsmodels.api as sm
from scipy import stats
from sklearn.model_selection import train_test_split, StratifiedKFold, GridSearchCV
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
from xgboost import XGBClassifier
warnings.filterwarnings("ignore")

from config import DERIVED, RESULTS, WORK
OUT = RESULTS / "theory"; OUT.mkdir(exist_ok=True, parents=True)
SEED, SPLIT_SEED, B = 2026, 20, 2000
rng = np.random.default_rng(SEED)

# ------------------------------------------------------------------ domains (a priori)
DOMAINS = {
    "Background": ["age", "grade", "female", "raceeth", "sexual_minority"],
    "Motivational": ["sad_hopeless", "bullying_count"],
    "Plan": ["plan"],
    "Acquired": ["fighting_any", "sexual_dating_violence_any", "school_victim_any", "other_drug_any"],
    "Practical": ["weapon_any"],
    "Disinhibition": ["early_onset_any", "nicotine_status", "alcohol_status", "marijuana_status", "sexual_behavior"],
    "Neutral": ["bmi", "sleep_hours", "fv_none_count", "no_breakfast", "drank_soda", "pa_5days", "sports_pe_any",
                "concussion", "dentist", "hiv_std_test_any"],
}
# alternative classifications examined in sensitivity analyses
ALT_MAPS = {"Concussion as acquired capability": ("concussion", "Neutral", "Acquired"),
            "Sleep duration as motivational": ("sleep_hours", "Neutral", "Motivational"),
            "Bullying as acquired capability": ("bullying_count", "Motivational", "Acquired")}
THEORY = ["Background", "Motivational", "Plan", "Acquired", "Practical", "Disinhibition"]
V2D = {v: k for k, vs in DOMAINS.items() for v in vs}
CAT_LEVELS = {"raceeth": ["White", "Asian", "Black", "Hispanic", "Other"], "nicotine_status": [0, 1, 2],
              "alcohol_status": [0, 1, 2], "marijuana_status": [0, 1, 2], "sexual_behavior": [0, 1, 2]}
FINAL18 = pd.read_csv(DERIVED / "vars_selected.csv").variable.tolist()

full = pd.read_csv(DERIVED / "yrbs_ideators_imputed_full.csv")
strata = full["sa"].astype(int).astype(str) + "_" + full["year"].astype(str)
train, test = train_test_split(full, test_size=0.30, stratify=strata, random_state=SPLIT_SEED)
train = train.sort_values(["year", "record"]).reset_index(drop=True)
test = test.sort_values(["year", "record"]).reset_index(drop=True)
y_tr, y_te = train.sa.astype(int).values, test.sa.astype(int).values
cv10 = StratifiedKFold(10, shuffle=True, random_state=SEED)


def vars_of(domains):
    return [v for d in domains for v in DOMAINS[d]]


def pipe(vars_, est):
    cat = [c for c in CAT_LEVELS if c in vars_]; num = [v for v in vars_ if v not in cat]
    ohe = OneHotEncoder(categories=[CAT_LEVELS[c] for c in cat], drop="first", handle_unknown="ignore", sparse_output=False)
    return Pipeline([("prep", ColumnTransformer([("num", StandardScaler(), num), ("cat", ohe, cat)])), ("clf", est)])


def fit_lr(vars_, tr=train, ytr=None, tune=True, C=0.1):
    ytr = tr.sa.astype(int).values if ytr is None else ytr
    p = pipe(vars_, LogisticRegression(solver="liblinear", max_iter=5000, C=C))
    if tune:
        gs = GridSearchCV(p, {"clf__C": [0.01, 0.03, 0.1, 0.3, 1, 3, 10]}, scoring="roc_auc",
                          cv=StratifiedKFold(10, shuffle=True, random_state=SEED), n_jobs=-1)
        gs.fit(tr[vars_], ytr); return gs.best_estimator_
    return p.fit(tr[vars_], ytr)


# ------------------------------------------------------------------ DeLong and bootstrap
def _midrank(x):
    J = np.argsort(x); Z = x[J]; N = len(x); T = np.zeros(N); i = 0
    while i < N:
        j = i
        while j < N and Z[j] == Z[i]: j += 1
        T[i:j] = 0.5 * (i + j - 1); i = j
    T2 = np.empty(N); T2[J] = T + 1; return T2


def delong(y, p1, p2):
    pos, neg = p1[y == 1], p1[y == 0]; m, n = len(pos), len(neg)
    preds = np.vstack([p1, p2]); order = np.r_[np.where(y == 1)[0], np.where(y == 0)[0]]
    preds = preds[:, order]; k = 2
    tx = np.array([_midrank(preds[r, :m]) for r in range(k)]); ty = np.array([_midrank(preds[r, m:]) for r in range(k)])
    tz = np.array([_midrank(preds[r]) for r in range(k)])
    aucs = tz[:, :m].sum(1) / m / n - (m + 1) / 2 / n
    v01 = (tz[:, :m] - tx) / n; v10 = 1 - (tz[:, m:] - ty) / m
    S = np.cov(v01) / m + np.cov(v10) / n
    L = np.array([1, -1]); z = (aucs[0] - aucs[1]) / np.sqrt(L @ S @ L)
    return aucs[0] - aucs[1], 2 * stats.norm.sf(abs(z))


IDX = [rng.integers(0, len(y_te), len(y_te)) for _ in range(B)]


def boot_ci(f):
    vals = []
    for ix in IDX:
        if 0 < y_te[ix].sum() < len(ix): vals.append(f(ix))
    return np.percentile(vals, [2.5, 97.5])


def auc_ci(p):
    lo, hi = boot_ci(lambda ix: roc_auc_score(y_te[ix], p[ix])); return roc_auc_score(y_te, p), lo, hi


def dauc(p_new, p_old):
    d, pv = delong(y_te, p_new, p_old)
    lo, hi = boot_ci(lambda ix: roc_auc_score(y_te[ix], p_new[ix]) - roc_auc_score(y_te[ix], p_old[ix]))
    return d, lo, hi, pv


def fmt(a, lo, hi, k=3): return f"{a:.{k}f} ({lo:.{k}f} to {hi:.{k}f})"


P = {}  # test-set predictions by model label


def predict(label, vars_, **kw):
    m = fit_lr(vars_, **kw); P[label] = m.predict_proba(test[vars_])[:, 1]; return m


# ------------------------------------------------------------------ 1. nested domain models
seq = [("M0 Background", ["Background"]), ("M1 + Motivational", ["Background", "Motivational"]),
       ("M2 + Plan", ["Background", "Motivational", "Plan"]),
       ("M3 + Acquired capability", ["Background", "Motivational", "Plan", "Acquired"]),
       ("M4 + Practical capability", ["Background", "Motivational", "Plan", "Acquired", "Practical"]),
       ("M5 + Disinhibition (theory model)", THEORY), ("M6 + Theory-neutral health behaviors", THEORY + ["Neutral"])]
rows = []; prev = None
for lab, doms in seq:
    predict(lab, vars_of(doms))
    a = auc_ci(P[lab]); r = {"model": lab, "n_predictors": len(vars_of(doms)), "test_AUC": fmt(*a),
                             "Brier": round(brier_score_loss(y_te, P[lab]), 3)}
    if prev:
        d, lo, hi, pv = dauc(P[lab], P[prev]); r.update({"delta_AUC_vs_previous": fmt(d, lo, hi), "DeLong_p": pv})
    rows.append(r); prev = lab
# single domains added to background, and capability block beyond plan
for d_ in ["Motivational", "Plan", "Acquired", "Practical", "Disinhibition", "Neutral"]:
    lab = f"Background + {d_}"; predict(lab, vars_of(["Background", d_]))
    d, lo, hi, pv = dauc(P[lab], P["M0 Background"])
    rows.append({"model": lab, "n_predictors": len(vars_of(["Background", d_])), "test_AUC": fmt(*auc_ci(P[lab])),
                 "Brier": round(brier_score_loss(y_te, P[lab]), 3), "delta_AUC_vs_previous": fmt(d, lo, hi) + " vs M0",
                 "DeLong_p": pv})
d, lo, hi, pv = dauc(P["M5 + Disinhibition (theory model)"], P["M2 + Plan"])
rows.append({"model": "Capability block (Acquired + Practical + Disinhibition) beyond M2",
             "delta_AUC_vs_previous": fmt(d, lo, hi), "DeLong_p": pv})
P["Final 18-predictor model"] = fit_lr(FINAL18, tune=False, C=0.1).predict_proba(test[FINAL18])[:, 1]
d, lo, hi, pv = dauc(P["M5 + Disinhibition (theory model)"], P["Final 18-predictor model"])
rows.append({"model": "Theory model (M5) vs final 18-predictor model", "test_AUC": fmt(*auc_ci(P["Final 18-predictor model"])),
             "delta_AUC_vs_previous": fmt(d, lo, hi), "DeLong_p": pv})
pd.DataFrame(rows).to_csv(OUT / "domain_increments.csv", index=False)

# leave one domain out of the theory model
rows = []
for d_ in THEORY[1:]:
    keep = [x for x in THEORY if x != d_]; lab = f"Theory model minus {d_}"; predict(lab, vars_of(keep))
    d, lo, hi, pv = dauc(P["M5 + Disinhibition (theory model)"], P[lab])
    rows.append({"dropped_domain": d_, "test_AUC_without": fmt(*auc_ci(P[lab])), "AUC_loss": fmt(d, lo, hi), "DeLong_p": pv})
pd.DataFrame(rows).to_csv(OUT / "domain_leave_one_out.csv", index=False)

# ------------------------------------------------------------------ 2. domain-level SHAP of the final model (logit scale)
m18 = fit_lr(FINAL18, tune=False, C=0.1)
pre, clf = m18.named_steps["prep"], m18.named_steps["clf"]
Xtr, Xte = pre.transform(train[FINAL18]), pre.transform(test[FINAL18])
names = pre.get_feature_names_out()
src = [n.split("__", 1)[1] for n in names]
src = [next(v for v in FINAL18 if s == v or s.startswith(v + "_")) for s in src]
phi = (Xte - Xtr.mean(0)) * clf.coef_[0]                       # exact linear SHAP (interventional), logit scale
feat = pd.DataFrame(phi, columns=names).T.groupby(src).sum().T  # per original predictor
dom = feat.T.groupby([V2D[v] for v in feat.columns]).sum().T     # per domain
tab = pd.DataFrame({"mean_abs_SHAP": dom.abs().mean(), "share_%": 100 * dom.abs().mean() / dom.abs().mean().sum(),
                    "predictors": [", ".join(v for v in FINAL18 if V2D[v] == k) for k in dom.columns]})
tab.sort_values("mean_abs_SHAP", ascending=False).to_csv(OUT / "domain_shap.csv")
feat.abs().mean().sort_values(ascending=False).to_csv(OUT / "predictor_shap_logit.csv")

# ------------------------------------------------------------------ survey-weighted logistic regression (Taylor linearization)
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


BASE = DOMAINS["Background"]
MAIN = BASE + ["sad_hopeless", "bullying_count", "plan", "acq_cat", "weapon_any", "disinh_count"]

# 3. cumulative painful and provocative experiences
X, b, V, dfree, w = svy_logit(d_all, MAIN)
rows = []
for k in range(4):
    m, g = margin(d_all, MAIN, b, V, w, lambda dd, k=k: dd.assign(acq_cat=k)); se = np.sqrt(g @ V @ g)
    rows.append({"PPE_count": f"{k}{'+' if k == 3 else ''}", "n": int((d_all.acq_cat == k).sum()),
                 "weighted_%": round(100 * np.average(d_all.acq_cat == k, weights=d_all.weight_pooled), 1),
                 "adjusted_prevalence_%": round(100 * m, 1), "lo": round(100 * (m - 1.96 * se), 1),
                 "hi": round(100 * (m + 1.96 * se), 1)})
ppe = pd.DataFrame(rows)
Xl, bl, Vl, _, _ = svy_logit(d_all, [t if t != "acq_cat" else "acq_count" for t in MAIN])
ors = or_table(Xl, bl, Vl, dfree, ["acq_count", "sad_hopeless", "bullying_count", "plan", "weapon_any", "disinh_count"])
ppe.to_csv(OUT / "ppe_gradient.csv", index=False); ors.to_csv(OUT / "main_svy_ORs.csv", index=False)

# 4. plan x capability interaction (multiplicative and additive)
INT = [t if t != "acq_cat" else "acq_count" for t in MAIN] + ["plan:acq_count", "plan:weapon_any", "plan:disinh_count"]
Xi, bi, Vi, _, wi = svy_logit(d_all, INT)
rows = or_table(Xi, bi, Vi, dfree, ["plan:"]).assign(scale="ratio of ORs").to_dict("records")
for var, hi_v in [("acq_count", 2), ("disinh_count", 2), ("weapon_any", 1)]:
    est = {}
    for pl in (0, 1):
        for v in (0, hi_v):
            est[(pl, v)] = margin(d_all, INT, bi, Vi, wi, lambda dd, pl=pl, v=v, var=var: dd.assign(
                **{"plan": pl, var: v, **({} if var != "acq_count" else {})}))
    # interaction contrast on the additive scale (percentage points)
    ic = (est[(1, hi_v)][0] - est[(1, 0)][0]) - (est[(0, hi_v)][0] - est[(0, 0)][0])
    gic = (est[(1, hi_v)][1] - est[(1, 0)][1]) - (est[(0, hi_v)][1] - est[(0, 0)][1]); se = np.sqrt(gic @ Vi @ gic)
    pd_plan = est[(1, hi_v)][0] - est[(1, 0)][0]; pd_noplan = est[(0, hi_v)][0] - est[(0, 0)][0]
    rows.append({"term": f"{var} ({hi_v} vs 0)", "scale": "additive (pp)", "PD_with_plan": round(100 * pd_plan, 1),
                 "PD_without_plan": round(100 * pd_noplan, 1), "IC": round(100 * ic, 1),
                 "lo": round(100 * (ic - 1.96 * se), 1), "hi": round(100 * (ic + 1.96 * se), 1),
                 "p": 2 * stats.norm.sf(abs(ic / se))})
pd.DataFrame(rows).to_csv(OUT / "interaction.csv", index=False)

# 5. planned vs unplanned attempts: stratified analyses
rows = []
NOPLAN = [t for t in [t if t != "acq_cat" else "acq_count" for t in MAIN] if t != "plan"]
for pl in (1, 0):
    sub = d_all[d_all.plan == pl]
    Xs, bs, Vs, dfs, _ = svy_logit(sub, NOPLAN)
    t = or_table(Xs, bs, Vs, dfs, ["sad_hopeless", "bullying_count", "acq_count", "weapon_any", "disinh_count"])
    t.insert(0, "stratum", "plan" if pl else "no plan")
    t["attempt_%_weighted"] = round(100 * np.average(sub.sa, weights=sub.weight_pooled), 1); t["n"] = len(sub)
    rows.append(t)
    # prediction within stratum: background + motivational vs + capability domains
    trs, tes = train[train.plan == pl], test[test.plan == pl]; yt = tes.sa.astype(int).values
    ma = fit_lr(vars_of(["Background", "Motivational"]), tr=trs); mb = fit_lr(vars_of(["Background", "Motivational", "Acquired", "Practical", "Disinhibition"]), tr=trs)
    pa = ma.predict_proba(tes[vars_of(["Background", "Motivational"])])[:, 1]
    pb = mb.predict_proba(tes[vars_of(["Background", "Motivational", "Acquired", "Practical", "Disinhibition"])])[:, 1]
    dd_, pv = delong(yt, pb, pa)
    rows.append(pd.DataFrame([{"stratum": ("plan" if pl else "no plan"), "term": "prediction: capability domains beyond background + motivational",
                               "aOR": np.nan, "AUC_bg_mot": round(roc_auc_score(yt, pa), 3), "AUC_with_capability": round(roc_auc_score(yt, pb), 3),
                               "delta_AUC": round(dd_, 3), "p": pv, "n": len(tes)}]))
pd.concat(rows).to_csv(OUT / "plan_strata.csv", index=False)

# ------------------------------------------------------------------ 6. structured screening rules (test set)
def rule_metrics(name, score, thr):
    pred = (score >= thr).astype(int); tp = ((pred == 1) & (y_te == 1)).sum(); fp = ((pred == 1) & (y_te == 0)).sum()
    fn = ((pred == 0) & (y_te == 1)).sum(); tn = ((pred == 0) & (y_te == 0)).sum()
    a = auc_ci(score.astype(float)); d, pv = delong(y_te, P["Final 18-predictor model"], score.astype(float))
    return {"rule": name, "AUC": fmt(*a), "threshold": thr, "sensitivity": round(tp / (tp + fn), 3),
            "specificity": round(tn / (tn + fp), 3), "PPV": round(tp / (tp + fp), 3), "NPV": round(tn / (tn + fn), 3),
            "model_minus_rule_AUC": round(d, 3), "DeLong_p": pv}


t = test
checklist = (t.sad_hopeless + (t.bullying_count > 0) + t.plan + t.fighting_any + t.sexual_dating_violence_any
             + t.school_victim_any + t.other_drug_any + t.weapon_any + t.early_onset_any + (t.nicotine_status == 2)
             + (t.alcohol_status == 2) + (t.marijuana_status == 2) + (t.sexual_behavior == 2)).values
pd.DataFrame([rule_metrics("Suicide plan", t.plan.values, 1),
              rule_metrics("Plan + persistent sadness (0-2)", (t.plan + t.sad_hopeless).values, 2),
              rule_metrics("Unit-weighted checklist of 13 risk indicators (>=4)", checklist, 4),
              rule_metrics("Unit-weighted checklist of 13 risk indicators (>=5)", checklist, 5),
              {"rule": "Final 18-predictor model", "AUC": fmt(*auc_ci(P["Final 18-predictor model"])), "threshold": 0.36}]
             ).to_csv(OUT / "heuristics.csv", index=False)

# ------------------------------------------------------------------ 7. additivity (supplement)
rows = []
for lab, depth in [("XGB depth 1 (additive)", 1), ("XGB depth 2 (two-way interactions)", 2), ("XGB depth 4", 4)]:
    gs = GridSearchCV(pipe(FINAL18, XGBClassifier(subsample=0.8, colsample_bytree=0.8, random_state=SEED, n_jobs=-1,
                                                     eval_metric="logloss", max_depth=depth)),
                      {"clf__learning_rate": [0.03, 0.05, 0.1], "clf__n_estimators": [100, 300, 600]},
                      scoring="roc_auc", cv=cv10, n_jobs=1).fit(train[FINAL18], y_tr)
    P[lab] = gs.predict_proba(test[FINAL18])[:, 1]
INTV = FINAL18 + ["plan_x_acq", "plan_x_dis"]
for df_ in (train, test):
    df_["plan_x_acq"] = df_.plan * df_[["fighting_any", "sexual_dating_violence_any", "school_victim_any", "other_drug_any"]].sum(1)
    df_["plan_x_dis"] = df_.plan * (df_.early_onset_any + (df_.nicotine_status == 2) + (df_.alcohol_status == 2)
                                    + (df_.marijuana_status == 2) + (df_.sexual_behavior == 2))
predict("LR + plan x capability terms", INTV)
for lab in ["LR + plan x capability terms", "XGB depth 1 (additive)", "XGB depth 2 (two-way interactions)", "XGB depth 4"]:
    d, lo, hi, pv = dauc(P[lab], P["Final 18-predictor model"])
    rows.append({"model": lab, "test_AUC": fmt(*auc_ci(P[lab])), "delta_vs_LR": fmt(d, lo, hi), "DeLong_p": pv})
pd.DataFrame(rows).to_csv(OUT / "additivity.csv", index=False)

# ------------------------------------------------------------------ 8. subgroups (supplement)
def cal(y, p):
    lp = np.log(p / (1 - p)); s = sm.GLM(y, sm.add_constant(lp), family=sm.families.Binomial()).fit().params[1]
    citl = sm.GLM(y, np.ones_like(lp), family=sm.families.Binomial(), offset=lp).fit().params[0]
    return citl, s


rows = []; p18 = P["Final 18-predictor model"]
groups = {"Sex": t.female.map({1: "Female", 0: "Male"}), "Race and ethnicity": t.raceeth,
          "Sexual identity": t.sexual_minority.map({1: "Sexual minority", 0: "Heterosexual"})}
for gname, g in groups.items():
    for lvl in sorted(g.unique()):
        ix = np.where(g.values == lvl)[0]; yy, pp = y_te[ix], p18[ix]
        bs = [roc_auc_score(yy[j], pp[j]) for j in (rng.integers(0, len(ix), len(ix)) for _ in range(1000)) if 0 < yy[j].sum() < len(j)]
        citl, slope = cal(yy, pp)
        rows.append({"group": gname, "level": lvl, "n": len(ix), "observed_%": round(100 * yy.mean(), 1),
                     "mean_predicted_%": round(100 * pp.mean(), 1), "AUC": fmt(roc_auc_score(yy, pp), *np.percentile(bs, [2.5, 97.5])),
                     "calibration_in_the_large": round(citl, 2), "calibration_slope": round(slope, 2)})
noR = [v for v in FINAL18 if v != "raceeth"]; P["no race"] = fit_lr(noR, tune=False, C=0.1).predict_proba(test[noR])[:, 1]
d, lo, hi, pv = dauc(P["no race"], p18)
rows.append({"group": "Model without race and ethnicity", "AUC": fmt(*auc_ci(P["no race"])), "level": f"delta {fmt(d, lo, hi)}, p={pv:.3f}"})
pd.DataFrame(rows).to_csv(OUT / "subgroups.csv", index=False)

# ------------------------------------------------------------------ 9. temporal precedence (supplement)
raw = pd.read_pickle(WORK / "analytic_raw.pkl")[["year", "record", "forced_sex", "sex_before13", "cig_before13",
                                                  "alc_before13", "mj_before13"]]
dt = d_all.merge(raw, on=["year", "record"], how="left")
dt["early_any"] = dt[["cig_before13", "alc_before13", "mj_before13"]].max(1)
TERMS = BASE + ["sad_hopeless", "bullying_count", "plan", "forced_sex", "sex_before13", "early_any"]
dtc = dt.dropna(subset=["forced_sex", "sex_before13", "early_any"])
Xt, bt, Vt, dft, _ = svy_logit(dtc, TERMS)
or_table(Xt, bt, Vt, dft, ["forced_sex", "sex_before13", "early_any", "sad_hopeless", "plan"]).assign(
    n=len(dtc), note="complete cases for precedent indicators (unimputed components)").to_csv(OUT / "temporal.csv", index=False)

# ------------------------------------------------------------------ 10. Shapley decomposition of discrimination across domains
# v(S) = test AUC of background + domains in S minus test AUC of background only; Shapley value averages each
# domain's increment over all orders of entry, so it does not depend on an arbitrary sequence.
from itertools import combinations
from math import factorial


def shapley(domains_map, players, tag):
    n = len(players); preds = {}
    for k in range(n + 1):
        for S in combinations(players, k):
            vs = [v for d_ in ("Background",) + S for v in domains_map[d_]]
            preds[S] = fit_lr(vs).predict_proba(test[vs])[:, 1]

    def values(ix):
        auc = {S: roc_auc_score(y_te[ix], p[ix]) for S, p in preds.items()}
        out = {}
        for pl in players:
            others = [q for q in players if q != pl]; s = 0.0
            for k in range(n):
                for S in combinations(others, k):
                    wgt = factorial(k) * factorial(n - k - 1) / factorial(n)
                    S1 = tuple(q for q in players if q in S or q == pl); S0 = tuple(q for q in players if q in S)
                    s += wgt * (auc[S1] - auc[S0])
            out[pl] = s
        return out

    point = values(np.arange(len(y_te)))
    boots = [values(ix) for ix in IDX[:500] if 0 < y_te[ix].sum() < len(ix)]
    total = sum(point.values())
    return pd.DataFrame([{"classification": tag, "domain": pl, "Shapley_AUC": round(point[pl], 4),
                          "lo": round(np.percentile([b[pl] for b in boots], 2.5), 4),
                          "hi": round(np.percentile([b[pl] for b in boots], 97.5), 4),
                          "share_%": round(100 * point[pl] / total, 1)} for pl in players])


PLAYERS = ("Motivational", "Plan", "Acquired", "Practical", "Disinhibition", "Neutral")
tabs = [shapley(DOMAINS, PLAYERS, "Main classification")]
for tag, (var, frm, to) in ALT_MAPS.items():
    alt = {k: [v for v in vs if v != var] for k, vs in DOMAINS.items()}; alt[to] = alt[to] + [var]
    tabs.append(shapley(alt, PLAYERS, tag))
pd.concat(tabs).to_csv(OUT / "domain_shapley.csv", index=False)

json.dump({k: list(v) for k, v in DOMAINS.items()}, open(OUT / "domains.json", "w"), indent=1)
print("done")
