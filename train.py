"""Train a research-only Cleveland heart disease logistic regression model."""
import json
import sys
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

names = ['age','sex','cp','trestbps','chol','fbs','restecg','thalach','exang','oldpeak','slope','ca','thal','target']
df = pd.read_csv(sys.argv[1], names=names, na_values='?')
X = df[names[:-1]]
y = (df.target > 0).astype(int)
Xtrain, Xtest, ytrain, ytest = train_test_split(X, y, test_size=.2, stratify=y, random_state=42)
pipe = make_pipeline(SimpleImputer(strategy='median'), StandardScaler(), LogisticRegression(max_iter=2000, random_state=42))
pipe.fit(Xtrain, ytrain)
prob = pipe.predict_proba(Xtest)[:,1]
imp, scale, model = pipe.steps[0][1], pipe.steps[1][1], pipe.steps[2][1]
artifact = {'features':names[:-1], 'median':imp.statistics_.tolist(), 'mean':scale.mean_.tolist(), 'scale':scale.scale_.tolist(), 'coef':model.coef_[0].tolist(), 'intercept':float(model.intercept_[0]), 'metrics':{'test_n':len(ytest),'auc':round(roc_auc_score(ytest,prob),3),'accuracy':round(accuracy_score(ytest,prob>=.5),3)}, 'training_n':len(ytrain)}
with open('dist/model.js','w') as f: f.write('window.CARDIO_MODEL = '+json.dumps(artifact)+';\n')
print(json.dumps(artifact['metrics']))
