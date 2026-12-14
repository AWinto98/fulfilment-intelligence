# Order grain and timing

Run from the repository root with PostgreSQL 17 and the Phase 1 batch already loaded. The synthetic database must contain the original fixture orders. The additional seller from the ingestion test is fine.

```sh
psql -X -d fulfilment_test -v fixture=1 -f sql/02_staging/build.sql -f tests/sql/02_edges.sql
psql -X -d fulfilment -f sql/02_staging/build.sql
psql -X -d fulfilment -f sql/02_staging/profile.sql
```

The build checks keys, creates views and reconciles counts and amounts inside one transaction. The views read the current raw batch immediately. **After every replacement, rerun the build successfully before using any downstream results.** A failed build rolls back its own definitions but cannot undo a separately committed raw load. The profiler rechecks keys in a consistent read-only snapshot.

## Column dictionary

All IDs are text except the positive integer item ordinal. Wall times retain the recorded clock without inferring a timezone. Treat all these views as internal. No queue should read future events, full-history counts or final statuses directly.

| Relation and field | Meaning | Earliest use in a historical queue |
|---|---|---|
| staging.orders.order_id, customer_id | Order key and customer reference | Purchase, for linkage |
| order_purchase_timestamp | Placement time | At purchase |
| order_estimated_delivery_date | Customer promise | Assume known at purchase, revisions unavailable. Use next midnight as the exclusive deadline |
| order_approved_at | Approval | When recorded by cutoff |
| order_delivered_carrier_date | Carrier handoff | When recorded by cutoff |
| order_delivered_customer_date | Receipt | Only when observed by cutoff for eligibility or historical outcomes |
| order_status | Final status without transition times | Retrospective only, including cancellations |
| staging.items.order_id, order_item_id, product_id, seller_id | One line per order and ordinal, product and seller references | Purchase-time assignment is an assumption. Changes are unknown |
| shipping_limit_date | Item shipping limit | Assignment time unknown. Keep separate from the customer promise |
| price, freight_value | Decimal line amounts | Confirm purchase-time availability before modelling |
| staging.sellers.seller_id, seller_zip_code_prefix, seller_city, seller_state | Seller key and location attributes | Link by key. Historical location changes unknown |
| staging.issues.source_table, source_key, field, reason | Order ID or order ID plus ordinal, field and missing or invalid classification | Audit only |
| analytics.order_items_summary.order_id, item_count, item_value, freight_value, seller_count | All item groups, including unmatched orders. Line count, sum of prices, sum of freight and distinct nonblank sellers | Same assumptions as items |
| analytics.order_sellers.order_id, seller_id | One link per distinct nonblank seller on an order | Same assumption as seller assignment |
| analytics.order_timeline | All order fields plus the four summary metrics | Mask by cutoff first. Missing items yield zero counts and unknown money |
| analytics.seller_samples.seller_id, orders, observed_deliveries | Distinct linked orders and those with receipt timestamps, including sellers with zero observations | Profiling only. Recompute history separately at each cutoff |

Missing or invalid typed values become NULL. A single unknown line amount makes that order's corresponding total unknown. Invalid or duplicate primary keys fail validation. Inversions and missing future milestones never remove an order from the timeline. An order with several sellers contributes once to each seller's sample. Summing samples across sellers would double-count some orders.

## Olist batch findings

The verified timeline contains 99,441 distinct orders and reconciles all 112,650 items, 13,591,643.70 in prices and 2,251,909.54 in freight. The bridge has 100,010 distinct order–seller pairs. No item lacked an order or seller match. All orders had a purchase timestamp and a promise. No parsed fields were invalid.

| Observation | Count |
|---|---:|
| Orders without items | 775 |
| Orders with multiple sellers | 1,278 |
| Missing approval | 160 |
| Missing carrier handoff | 1,783 |
| Missing customer delivery | 2,965 |
| Delivered status without delivery timestamp, included above | 8 |
| Handoff before approval | 1,359 |
| Delivery before handoff | 23 |
| Approval, customer delivery or promised date before purchase | 0 |

These categories can overlap. Retain all orders. Do not invent times for the eight delivered records or label them late from missing evidence. Flag conflicting events only once both are visible. Route uncertain milestones for manual review.

Of 3,095 sellers, 125 have no observed deliveries and 2,291 have fewer than 20 even across the entire dataset. The median is six. Use an observable marketplace fallback for sparse histories and retain sample sizes. Among 96,476 observed deliveries, the median purchase-to-receipt interval was about 10 days and the 90th percentile was about 23 days.

## Candidate morning windows

Use Monday boundaries, start inclusive and end exclusive. Assign by snapshot date. These are proposals based on data coverage, before comparing strategies.

| Purpose | Start | End |
|---|---|---|
| Development | 2017-04-03 | 2018-01-01 |
| Validation | 2018-01-01 | 2018-04-02 |
| Evaluation | 2018-04-02 | 2018-07-02 |

Use earlier observations for history and later deliveries for follow-up only when available. The week of 2018-08-20 has 1,071 purchases, falling to 130 the following week. No September or October purchase cohort has recorded receipts. Ending evaluation before July leaves about eight weeks before the drop. This does not guarantee complete outcomes. Report censoring and unknown outcomes separately. For model training, also enforce label availability and separate overlapping orders across partitions.
