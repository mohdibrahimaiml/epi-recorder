# Governance (how this project is run)

**Status:** founder-led. The paid products are EPI Approvals, which runs on the
customer's own server, and EPI Cloud, sold at $300 a month by card or invoice or included in EPI Approvals.
EPI Cloud also has a free workspace (storage and sharing). All paid plans (EPI Cloud, EPI Approvals
and Enterprise) include the hosted witness. Verifying a file is free on every plan. This page states
the current reality, not an aspiration. It changes when reality does.

## Who decides

- **Maintainer:** mohdibrahimaiml (repo owner). Final say on scope, releases,
  and security.
- **Paid plans:** EPI Cloud, EPI Approvals and Enterprise. EPI Approvals is bought by card or by invoice;
  EPI Cloud is $300 a month by card or invoice; Enterprise is arranged directly. Free is self-serve
  ([plans page](https://epilabs.org/plans)).
  Partners get founding terms and direct feedback calls; they advise, they
  do not vote.
- **Decisions with lasting cost** are recorded as [ADRs](./adr/README.md).
  If it isn't in an ADR, it was a judgment call, not a commitment.

## Near-term direction

`CHANGELOG.md` `[Unreleased]` is the near-term list, tracked in
[ROADMAP](./ROADMAP.md) (committed vs considering, no dates). There is no
other public roadmap document; a roadmap that isn't maintained is worse
than none.

## Releases

- Version in `pyproject.toml` is the truth; docs track it until the next bump.
- Releases go through the release gate (`pytest -m "not browser and not
  experimental"`), tag-vs-version refusal, and Trusted Publishing to PyPI.
  Process: [RELEASING](./RELEASING.md).
- Git tags are signed going forward (`git tag -s`; verify with `git tag -v`).

## Security

Reports to `security@epilabs.org` per [../SECURITY.md](../SECURITY.md)
(5-day ack, safe harbour, supported-versions table). No bug bounty.

## Commercial

EPI Labs (epilabs.org) operates EPI Cloud. Support expectations:
[SUPPORT](../SUPPORT.md). Data terms: [DPA](./DPA.md),
[SUBPROCESSORS](./SUBPROCESSORS.md), [DATA-RETENTION](./DATA-RETENTION.md).
