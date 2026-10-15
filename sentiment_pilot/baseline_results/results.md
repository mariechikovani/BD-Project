# Sentiment baseline: first run

These scores measure agreement with AI-generated labels accepted by Jade. They are not independent human accuracy estimates.

| Method | Accuracy | Macro-F1 |
| --- | ---: | ---: |
| TF-IDF + logistic regression | 0.469 | 0.392 |
| Most-frequent-class baseline | 0.418 | 0.147 |

Every row was predicted once by a model trained without its story group. The vectorizer was also fitted only on that fold's training rows. Five folds, seed 42, no tuning. Shared articles stayed together.

The saved model was subsequently refitted on all 177 rows. Do not evaluate that fitted model on these same training rows and call it test accuracy.

Review `cross_validation_predictions.csv` to understand mistakes. Any decisions informed by those mistakes make this a development dataset. Collect a separate blind human-labelled test set before claiming general performance.

Unclear remains its own class. Confidence thresholds, model choice and how to handle ambiguity have not been tuned. All scores are unweighted pilot-sample metrics.
