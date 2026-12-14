# Local data

Review the [Olist dataset terms](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) before loading or publishing data. Create `data/raw/` and `data/processed/` locally if absent. Git ignores everything in this directory except this guide.

Keep the original files unchanged in `data/raw/`. Start with these three files.

- `olist_orders_dataset.csv`
- `olist_order_items_dataset.csv`
- `olist_sellers_dataset.csv`

Inspect missing values, delivery timestamps, status history and key uniqueness before loading. An order can contain items from multiple sellers. Check the order count after each join.

Use `data/processed/` for derived local files. Keep real order records out of test fixtures.

## Profile before import

The [Olist listing](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) identifies [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Record the source, retrieval date, version and applicable terms alongside a private profile. Check attribution, noncommercial use and share-alike requirements before sharing adapted material. The scripts do not download data.

```sh
mkdir -p data/processed
python3 scripts/prepare_data.py data/raw > data/processed/profile.json
```

Check the exit status before using the report. Inspect row counts, missing fields, status frequencies and timestamps outside the expected YYYY-MM-DD HH:MM:SS format. Dates are reported without timezone conversion. Semantic anomalies remain available for later staging checks.

The loader expects UTF-8 comma-separated files with the exact headers and column order shown in the synthetic fixtures. It rejects missing or header-only files, wrong column counts, invalid encoding and NUL bytes. It preserves identifiers as text, including leading zeroes. Empty fields become SQL NULL. Each file has a SHA-256 digest. The batch fingerprint hashes the concatenated hex digests in orders, order items, sellers order.

After reviewing the profile, use a dedicated working database and run `PGDATABASE=fulfilment scripts/load_data.sh data/raw`. Inspect raw.load_manifest and reconcile the three counts and fingerprint with the private profile. Keep synthetic and real batches in separate databases if both must remain available.
