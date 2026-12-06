# BD-Project

## Weekly and bi-weekly evaluation

Run from the repository root, in this order:

```bash
python src/create_crypto_period_targets.py
python src/weekly_financial_features.py
python src/run_text_pipeline.py weekly-text
python src/evaluate_periods.py
```

The last step compares daily, weekly and bi-weekly data and writes its tables and charts to `data/processed/evaluation/`. It needs `pandas`, `scipy`, `statsmodels` and `matplotlib`.
