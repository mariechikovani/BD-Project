# Guardian Open Platform key: setup

The Guardian's content API needs a free developer key. Only you can create the
account. Never paste the key into chat, code, notebooks or Git.

## 1. Register (in your browser)

1. Open the official access page: https://open-platform.theguardian.com/access/
2. Choose **Register for a developer key** and complete the form. Describe the
   use honestly, e.g. "Non-commercial university Big Data project: collecting
   headlines and metadata of 2023–2025 articles mentioning Apple, Microsoft,
   Nvidia or cryptocurrency for research."
3. Read the terms shown there, especially usage limits and any rules on storing
   or displaying content, before accepting. Tell me if they restrict storage of
   article text, and I'll keep body text out of MongoDB.
4. The key arrives by email.

## 2. Store the key locally

In Terminal, from the `BD-Project` folder:

```bash
touch .env && chmod 600 .env
open -e .env
```

Add this line in TextEdit, replacing the placeholder with your key, then save:

```
GUARDIAN_API_KEY=<your key here>
```

`.env` is already git-ignored (root `.gitignore`, line 151). Confirm with:

```bash
git check-ignore -v .env
```

## 3. Check and run

```bash
conda activate bd-sentiment
python src/run_text_pipeline.py guardian check
python src/run_text_pipeline.py guardian fetch
python src/run_text_pipeline.py guardian build
```

`check` only confirms a key is present; it makes no request and prints no key.
`fetch` requests every result page at under one request per second and saves
raw pages under `data/raw/news/guardian/<run>/` (git-ignored). The logged URLs
show `api-key=REDACTED`.
