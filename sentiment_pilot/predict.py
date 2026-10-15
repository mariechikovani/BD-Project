"""Try the trained baseline on a company-specific headline."""
import argparse
from pathlib import Path
import joblib
from train import TARGETS, text_input

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--target', required=True, choices=list(TARGETS))
parser.add_argument('--headline', required=True)
parser.add_argument('--model', type=Path,
                    default=Path(__file__).resolve().parent / 'artifacts' / 'sentiment_baseline.joblib')
args = parser.parse_args()
bundle = joblib.load(args.model)
print(bundle['pipeline'].predict([text_input(args.headline, args.target)])[0])
