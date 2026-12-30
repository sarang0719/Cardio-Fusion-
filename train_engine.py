"""Train and evaluate models on the UCI Cleveland dataset; no patient data is stored."""
import argparse, json
from pathlib import Path
import joblib
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier, StackingClassifier
from sklearn.metrics import accuracy_score, roc_auc_score, confusion_matrix, brier_score_loss
from sklearn.model_selection import train_test_split, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

NAMES = ['age','sex','cp','trestbps','chol','fbs','restecg','thalach','exang','oldpeak','slope','ca','thal']
ROOT = Path(__file__).resolve().parent

def run(path):
    df = pd.read_csv(path, names=NAMES+['target'], na_values='?')
    df = df.drop_duplicates().reset_index(drop=True)
    X, y = df[NAMES], (df.target > 0).astype(int)
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=.2, random_state=42, stratify=y)
    candidates = {
        'logistic_regression': make_pipeline(SimpleImputer(strategy='median'), StandardScaler(), LogisticRegression(max_iter=2000, random_state=42)),
        'random_forest': make_pipeline(SimpleImputer(strategy='median'), RandomForestClassifier(n_estimators=150, max_depth=5, random_state=42, n_jobs=1)),
        'gradient_boosting': make_pipeline(SimpleImputer(strategy='median'), GradientBoostingClassifier(random_state=42)),
        'xgboost': make_pipeline(SimpleImputer(strategy='median'), XGBClassifier(n_estimators=100, max_depth=3, learning_rate=.05, n_jobs=1, random_state=42, eval_metric='logloss')),
    }
    try:
        from catboost import CatBoostClassifier
        candidates['catboost'] = make_pipeline(SimpleImputer(strategy='median'), CatBoostClassifier(iterations=150, depth=4, learning_rate=.05, verbose=False, thread_count=1, random_seed=42, allow_writing_files=False))
    except ImportError:
        print('CatBoost unavailable; install requirements to include it.')
    models = dict(candidates)
    models['stacking'] = StackingClassifier(estimators=list(candidates.items()), final_estimator=LogisticRegression(max_iter=2000), cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42), n_jobs=1)
    metrics = {}
    for name, model in models.items():
        model.fit(X_train, y_train)
        p = model.predict_proba(X_test)[:, 1]
        tn, fp, fn, tp = confusion_matrix(y_test, p >= .5).ravel()
        metrics[name] = {'accuracy':float(accuracy_score(y_test, p>=.5)), 'roc_auc':float(roc_auc_score(y_test,p)), 'sensitivity':float(tp/(tp+fn)), 'specificity':float(tn/(tn+fp)), 'brier':float(brier_score_loss(y_test,p))}
    artifact = {'models':models, 'metrics':metrics, 'features':NAMES, 'training_n':len(X_train), 'test_n':len(X_test), 'dataset':'UCI Cleveland heart disease', 'target':'Presence of angiographic heart disease (original label > 0)', 'version':'cleveland-stack-1', 'seed':42}
    (ROOT/'artifacts').mkdir(exist_ok=True)
    joblib.dump(artifact, ROOT/'artifacts'/'clinical.joblib')
    (ROOT/'artifacts'/'metrics.json').write_text(json.dumps({k:v for k,v in artifact.items() if k != 'models'}, indent=2))
    print(json.dumps(metrics, indent=2))

UCI_URL = 'https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/processed.cleveland.data'

def download(dest):
    """Fetch the official UCI file. Needs network access to archive.ics.uci.edu."""
    import requests
    resp = requests.get(UCI_URL, timeout=60); resp.raise_for_status()
    dest.parent.mkdir(exist_ok=True); dest.write_bytes(resp.content)
    return dest

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description='Train the research model. Without a path, downloads the UCI Cleveland file.')
    parser.add_argument('dataset', nargs='?', help='path to processed.cleveland.data')
    args=parser.parse_args()
    path = Path(args.dataset) if args.dataset else download(ROOT/'artifacts'/'processed.cleveland.data')
    print(f'Training on {path}')
    run(str(path))
