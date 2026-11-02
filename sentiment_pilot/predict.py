"""Try a trained baseline on a company-specific headline.

The input text is prepared the same way as during training: original or
masked company names. Newer models record this in the saved bundle; for the
two saved October 2026 models (which do not) pass --preprocessing.
"""
import argparse
from pathlib import Path
import joblib
from train import TARGETS, text_input as original_input
from train_masked import text_input as masked_input

PREPARE = {'original': original_input, 'masked': masked_input}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--target', required=True, choices=list(TARGETS))
parser.add_argument('--headline', required=True)
parser.add_argument('--model', type=Path,
                    default=Path(__file__).resolve().parent / 'artifacts' / 'sentiment_baseline.joblib')
parser.add_argument('--preprocessing', choices=list(PREPARE),
                    help='Required if the saved model does not record its preprocessing.')
args = parser.parse_args()
bundle = joblib.load(args.model)
recorded = bundle.get('preprocessing')
if recorded and args.preprocessing and recorded != args.preprocessing:
    parser.error(f'Model was trained with {recorded!r} preprocessing, not {args.preprocessing!r}.')
mode = recorded or args.preprocessing
if mode is None:
    parser.error('This model does not record its preprocessing; pass --preprocessing original or masked.')
print(bundle['pipeline'].predict([PREPARE[mode](args.headline, args.target)])[0])
