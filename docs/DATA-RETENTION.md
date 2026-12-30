# Data retention and deletion (EPI Cloud)

**Product version:** 4.13.4. Related: [SUBPROCESSORS](./SUBPROCESSORS.md),
[DPA](./DPA.md), [CLOUD](./CLOUD.md). Plan entitlements are enforced by the
hosted service, which is not in this repository; the table below states them in
product words.

Open-source use keeps no data with EPI Labs at all: sealed `.epi` files live
wherever you put them, and `epi verify` runs offline.

## Retention by plan

| Plan | Customers | Stored files | Retention | Share links |
|------|-----------|-------------|-----------|-------------|
| Free | 1 | 10 a year | 30 days | 1 (7 days) |
| EPI Cloud | 3 | 1,000 a year | kept while subscribed | unlimited |
| EPI Approvals | 3 | 1,000 a year | kept while subscribed | unlimited |
| Enterprise | as agreed | as agreed | kept while subscribed | unlimited |

This is about files stored in EPI Cloud. EPI Approvals itself runs on the customer's own server, and the customer
decides there how long everything is kept.

Two rules follow from the plan change code:

- **After a paid plan ends** (cancel, or a failed payment that runs past its
  14-day grace), existing files get a 90-day export window. They are not
  deleted immediately.
- **Upgrading extends existing files** to the longer limit, so a payment never
  leaves a file on a shorter clock. A move to a smaller paid plan
  never shortens a file either: files that are there keep their
  "kept while subscribed" deadline and only new files use the new plan.

Verification is never metered. A file has at most 25 MB. Expiry is enforced,
not promised: every upload stores `retention_until`, and a nightly job deletes
what is past it (audit-logged per file, `artifact.retention_delete`). The bytes
do not come back. A legal hold pauses deletion for that file until released.

## What "deleted" means

- **Files:** the file is deleted from storage, and its title and the list of
  what was in it from the database. An empty entry stays, with a number,
  fingerprints, the size and dates, and a line in the audit log. Older copies
  of the database can still hold the title ([Backups](#backups)).
- **Lines of the outside witness:** the log is ordered and hash-chained, and
  the signed total of each day goes into a public log that others run. A single
  line cannot be taken out without breaking the chain; that is the point of a
  witness. A line about a sealed file holds fingerprints, counts and times. A
  line about a decision also names the action, who decided, and the decision
  ([every field](./trust/ZERO-DATA-DEPLOYMENT.md#exactly-what-leaves)). Closing
  a customer frees its plan slot but does not rewrite the log. If a whole
  account is removed (below), the signed totals stay; there are no names in them.
- **Activation metrics:** the first time an account signs in, creates a workspace,
  connects a computer, uploads a run and creates a share link is recorded as a
  pseudonymous user id, event name and timestamp. No email, prompt, model output
  or artifact content is stored, and the rows are deleted with the account.
- **Share uploads:** `epi share` links honor `--expires`, capped at 30 days. Ask
  for early deletion any time.

## Take everything out, or delete it

- **Export:** an owner presses "Download everything" in EPI Cloud, under
  "Numbers & export". It gives every signed file, a list with fingerprints, what
  the outside witness heard, and how to check all of it offline.
- **One file:** an owner deletes it under "Records".
- **The whole account:** a company on Free without files and without lines of
  the witness is deleted by its owner in EPI Cloud. Otherwise email
  `mohdibrahim@epilabs.org` with the name of the company: account, files and
  queryable metadata, confirmed in writing. Target: completed within 30 days,
  usually much faster.

## Backups

The database is copied every day: accounts, companies, the list of files with
their titles, links and the signed totals. Each copy is deleted after 90 days.
The files themselves and the lines of the witness are not in it. A restore is
documented per incident. Nothing is archived indefinitely.
