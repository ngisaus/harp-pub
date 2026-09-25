# Deployment

Not written yet — deliberately. Deploy once the pipeline runs end to end
locally, not before.

Adapt from `tracemark-eo/Billerud/main.tf`, which already provisions the
pattern we need:

- a per-client service account with five roles
  (`bigquery.jobUser`, `bigquery.dataEditor`, `earthengine.writer`,
  `logging.logWriter`, `serviceusage.serviceUsageConsumer`)
- Pub/Sub topics and Cloud Scheduler jobs
- Cloud Functions Gen 2, ingress internal-only

## Before any of that

1. Three projects: `ngis-harmac-tms-{dev,tst,prd}-uswe1`
2. **Earth Engine registered on each** — separate from IAM, easily forgotten,
   blocks everything
3. A staging bucket
4. BigQuery datasets

Nothing runs as a person. Humans authenticate to deploy; the service account
does the work.
