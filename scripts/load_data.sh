#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z ${1:-} ]]; then
    printf 'Usage: PGDATABASE=database %s CSV_DIRECTORY\n' "$0" >&2
    exit 2
fi
if [[ -z ${PGDATABASE:-} ]]; then
    printf 'Set PGDATABASE to the project database before loading data.\n' >&2
    exit 2
fi
if ! [[ "$PGDATABASE" =~ ^[a-zA-Z0-9_]+$ ]]; then
    printf 'Use a plain database name containing letters, digits or underscores.\n' >&2
    exit 2
fi
for program in python3 psql; do
    if ! command -v "$program" >/dev/null 2>&1; then
        printf '%s is required to load data.\n' "$program" >&2
        exit 1
    fi
done

repo_root=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
umask 077
mkdir -p -- "$repo_root/.local"
work_dir=$(mktemp -d "$repo_root/.local/load.XXXXXXXX")
trap 'rm -rf -- "$work_dir"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

source_dir=$1
if [[ $source_dir != /* ]]; then
    source_dir="$PWD/$source_dir"
fi
python3 "$repo_root/scripts/prepare_data.py" "$source_dir" "$work_dir"
cd -- "$work_dir"

# Use a database-scoped advisory lock before the idempotent schema DDL.
psql --dbname="$PGDATABASE" --no-psqlrc --quiet --set=ON_ERROR_STOP=1 \
    --command='BEGIN ISOLATION LEVEL READ COMMITTED' \
    --command="SET LOCAL search_path = pg_catalog, pg_temp; SET LOCAL client_encoding = 'UTF8'" \
    --command='DO $$ BEGIN PERFORM pg_advisory_xact_lock(1219059039, 1); END $$' \
    --file="$repo_root/sql/01_schema/01_namespaces.sql" \
    --file="$repo_root/sql/01_schema/02_raw.sql" \
    --file=- <<'SQL'
LOCK TABLE raw.orders, raw.order_items, raw.sellers, raw.load_manifest
    IN SHARE ROW EXCLUSIVE MODE;

CREATE TEMP TABLE incoming_batch (LIKE raw.load_manifest INCLUDING ALL)
    ON COMMIT DROP;
\copy pg_temp.incoming_batch (fingerprint, orders_count, order_items_count, sellers_count) FROM 'meta.csv' WITH (FORMAT csv)

SELECT EXISTS (
    SELECT 1
    FROM raw.load_manifest AS current_batch
    JOIN pg_temp.incoming_batch AS incoming USING (fingerprint)
) AS same_batch
\gset

\if :same_batch
    COMMIT;
    \echo Fingerprint already loaded. Skipping batch.
\else
    CREATE TEMP TABLE incoming_orders (LIKE raw.orders) ON COMMIT DROP;
    CREATE TEMP TABLE incoming_order_items (LIKE raw.order_items) ON COMMIT DROP;
    CREATE TEMP TABLE incoming_sellers (LIKE raw.sellers) ON COMMIT DROP;

\copy pg_temp.incoming_orders (order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at, order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date) FROM 'orders.csv' WITH (FORMAT csv, HEADER true)
\copy pg_temp.incoming_order_items (order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value) FROM 'order_items.csv' WITH (FORMAT csv, HEADER true)
\copy pg_temp.incoming_sellers (seller_id, seller_zip_code_prefix, seller_city, seller_state) FROM 'sellers.csv' WITH (FORMAT csv, HEADER true)

    DO $$
    DECLARE
        batch pg_temp.incoming_batch%ROWTYPE;
    BEGIN
        SELECT * INTO STRICT batch FROM pg_temp.incoming_batch;
        IF batch.orders_count <> (SELECT count(*) FROM pg_temp.incoming_orders)
           OR batch.order_items_count <> (SELECT count(*) FROM pg_temp.incoming_order_items)
           OR batch.sellers_count <> (SELECT count(*) FROM pg_temp.incoming_sellers) THEN
            RAISE EXCEPTION 'Staged row counts differ from the validated CSV counts';
        END IF;
    END
    $$;

    DELETE FROM raw.order_items;
    DELETE FROM raw.orders;
    DELETE FROM raw.sellers;

    INSERT INTO raw.orders (
        order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at,
        order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date
    )
    SELECT order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at,
           order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date
    FROM pg_temp.incoming_orders;

    INSERT INTO raw.order_items (
        order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value
    )
    SELECT order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value
    FROM pg_temp.incoming_order_items;

    INSERT INTO raw.sellers (seller_id, seller_zip_code_prefix, seller_city, seller_state)
    SELECT seller_id, seller_zip_code_prefix, seller_city, seller_state
    FROM pg_temp.incoming_sellers;

    INSERT INTO raw.load_manifest (fingerprint, orders_count, order_items_count, sellers_count)
    SELECT fingerprint, orders_count, order_items_count, sellers_count
    FROM pg_temp.incoming_batch
    ON CONFLICT (singleton) DO UPDATE SET
        fingerprint = EXCLUDED.fingerprint,
        orders_count = EXCLUDED.orders_count,
        order_items_count = EXCLUDED.order_items_count,
        sellers_count = EXCLUDED.sellers_count,
        loaded_at = EXCLUDED.loaded_at;

    COMMIT;
    \echo Published CSV batch.
\endif
SQL
