# EPI Approvals: guide for IT, security and privacy

**Product version:** 4.13.1 of `epi-recorder`, 1.5 of EPI Approvals. The same guide comes with
the product. Short answers for a questionnaire, also as a file:
[epilabs.org/security](https://epilabs.org/security).

For whoever runs it, and for whoever has to say yes to it.

- It is one program on one machine of yours, or one container. All its data is in one folder.
- There is no account with us, and nothing is sent to us.
- People use it in the browser of their phone or computer. Your AI calls it over https with a key.
- If it is down, nothing that needs approval runs. The AI gets an error instead.
- Everyone who decides can [stop an AI](#stop-an-ai) with one press. Only an admin lets it go on.

## Run it in a container

Save this as `Dockerfile`:

```dockerfile
FROM python:3.12-slim
RUN useradd --uid 10001 --create-home epi && install -d -o epi -g epi -m 700 /data
# install.txt holds your install line. It stays out of the image, so your key does too.
RUN --mount=type=secret,id=install --mount=type=bind,target=/here cd /here && sh /run/secrets/install
USER 10001
ENV EPI_APPROVALS_FOLDER=/data EPI_LICENSE_FILE=/data/license.json
VOLUME /data
EXPOSE 8790
HEALTHCHECK CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8790/healthz')"
ENTRYPOINT ["epi", "approvals", "start", "--host", "0.0.0.0", "--log"]
```

Save your own install line (it starts with `pip install`) as `install.txt` next to it. Settings
go in a file `epi.env`; it can be empty at first. Then:

```bash
docker build --secret id=install,src=install.txt -t epi-approvals .
docker run -d --name epi-approvals --restart unless-stopped \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --env-file epi.env -v epi-approvals:/data -p 127.0.0.1:8790:8790 \
  epi-approvals --team "Your company" --url https://approvals.your-company.com
docker logs epi-approvals                                      # the link for the first admin
```

It runs without root rights and writes only to `/data`. Put the https proxy you already use in
front of port 8790. Choose the address before people join: a device works only on the address it
was set up on.

- **The licence** is one file, `license.json`. An admin adds it in the browser, on the page
  `/licence`, or you copy it to `/data/license.json`. It works at once, nothing restarts.
- **Run one copy.** On Kubernetes: one replica, strategy `Recreate`, a `ReadWriteOnce` volume on
  `/data`, and probes on `/healthz`.
- **Keep `/data` on a disk, not on a network share.** NFS, SMB and Azure Files can damage it.
- Without a container, any service manager will do: `epi approvals start` stays in the foreground
  and stops cleanly.

## Sign in with your company account

People can sign in with Microsoft Entra ID, Okta, Google Workspace, Keycloak or any other
provider that speaks OpenID Connect. Whoever leaves your company is then locked out where you
manage your accounts, within 12 hours.

1. At your provider, make a **web application** with this redirect address:
   `https://approvals.your-company.com/company/back`. Allow only the people who need it.
2. Put three lines in `epi.env` (or the environment of the server) and restart:

```
EPI_OIDC_ISSUER=https://login.microsoftonline.com/<your tenant id>/v2.0
EPI_OIDC_CLIENT_ID=...
EPI_OIDC_CLIENT_SECRET=...
```

3. On the **People** page, give everyone their work email address.

| Provider | `EPI_OIDC_ISSUER` |
|---|---|
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant id>/v2.0` |
| Okta | `https://<your company>.okta.com` |
| Google Workspace | `https://accounts.google.com` |
| Keycloak | `https://<your server>/realms/<realm>` |

`epi approvals company` says whether the provider answers. The first sign-in links the company
account to the person with that address. After that only the account counts, so an address that
goes to a new colleague opens nothing.

Each decision is still signed on the person's own device, with Face ID, a fingerprint or a PIN.
The company account says who may come in; the device proves who decided. If your provider is
down, start the server without the three lines: people then sign in with their device alone.

## Who can do what

| | Can |
|---|---|
| A person | See and answer what was sent to them. Stop an AI, at any time. |
| An admin | Also see all records, add and remove people and devices, make keys for AIs, let a stopped AI go on, plant tests, download reports. |
| Whoever controls the machine | Everything in the folder, including the server's own key. |

- **Someone leaves:** disable their company account (out within 12 hours), or remove them on the
  People page (out at once). If they signed what an AI may do alone, that ends too.
- **A phone is lost:** People, the person, **Remove** next to the device. What it signed before
  stays valid.
- **A key of an AI leaks:** remove it on the Connect page. It never could approve anything; it can
  only ask.
- **Two people have to decide** (four eyes, maker-checker): your developer writes `people=2` at that
  action. Two different people then sign, each on their own device. Nobody can sign that rule away
  alone: a permission to act without asking needs two signatures there too.

## If your customers' people sign

You sell software or a service with AI in it, and the people who decide work for your customers? Your
licence allows that, and they need none of their own. You run EPI Approvals, and **each of your
customers gets a separate one**, with a folder, an address and an AI key of its own. Never put two
customers on one server: a question without a name goes to everyone there who decides, whoever stops
an AI stops it for all and everyone reads why, and one number would mix the cases of both.

In a container it is the same image once more, with another name, volume, port and address:

```bash
docker run -d --name epi-approvals-lakeside --restart unless-stopped \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --env-file lakeside.env -v epi-approvals-lakeside:/data -p 127.0.0.1:8791:8790 \
  epi-approvals --team "Lakeside Health Plan" --url https://lakeside.approvals.your-company.com
```

- Add the same `license.json` to each. Your software takes the address and the key of the customer
  whose case it is: `ask(..., server=Server(url, key))`.
- Admins see everything on their server. Whether your customer gets one, or only people who decide, is
  for the two of you to agree.
- Every customer has a number of its own for how often the AI is wrong, and signs limits of its own.

## Stop an AI

Everyone who decides can do it: right after a no, on the first page, or on the **Connect** page. They
write one line why. All admins see it at once, and get a message if messages are on.

| From then on | How fast |
|---|---|
| Nothing it asks for happens. What is waiting is closed. What was approved but not done yet no longer counts. | At once |
| It does nothing alone, also not under a signed permission. | At once |
| Actions below your limits, which run without asking (`when=`), do not run either. | Within 5 seconds |

Your AI gets the error `Stopped` with the reason, over the web the status 423. Only an admin lets it
go on, again with one line why. Then signed permissions count again; what was approved before does
not. A repaired version can be approved while the AI is stopped. Both are in the log and in the report.

What you should know before you rely on it:

- **It stops what goes through EPI Approvals.** An AI with a password of its own to your shop or
  bank system can still use that. Give such access only to the code that asks first.
- **If the server cannot be reached,** nothing that needs approval runs. Actions below your limits go
  by its last answer, and run when there was none. If even those must not run without the server,
  leave out `when=` and sign a permission for them instead: then every one asks.
- **Not Python?** Before an action that needs no approval, ask `GET /api/agent` with the key of the
  AI. It answers `{"name": "refund-agent", "stopped": false}`, or 423 with the reason.

## What is stored, and for how long

| Stored, only in the folder | Not stored |
|---|---|
| Names, and if you enter them: work email, role, qualification, day of training | Passwords |
| The public key of each device | Faces, fingerprints and PINs. They never leave the device |
| Each question, its values and documents, who answered what and when, how long the page was open | IP addresses, browser details |
| A log of what admins and people did, also who stopped an AI and why | |

- **You decide how long.** `epi approvals delete --before 2020-01-01` shows what would go; with
  `--yes` it deletes it for good. What is waiting or still in force stays. Older backups still
  have it.
- **Planted mistakes** are mostly copies of old decisions. A copy goes only to somebody who was
  asked about the old one too, but did not open it in the last two weeks. It is deleted together
  with the old one.
- **Send as little as you can.** An order number is enough for most decisions; a name often is not
  needed. A name on a signed decision cannot be taken out later without breaking the proof.
- **Encryption.** On the way: your https proxy. On the disk: use the disk or volume encryption you
  already use. The program does not encrypt the folder itself.

## Connections it makes

None, unless you switch one on:

| To | When | Switched on by |
|---|---|---|
| Your sign-in provider | People sign in | `EPI_OIDC_ISSUER` |
| Your mail server | A decision is waiting | `EPI_SMTP_HOST` |
| Slack or Teams | A decision is waiting | `EPI_APPROVALS_SLACK_URL`, `EPI_APPROVALS_TEAMS_URL` |
| An outside witness | Somebody decided, or an approved action ran | `epi cloud login` where your AI runs, or `EPI_WITNESS_URL` |
| EPI Labs | Usage numbers of the `epi` command, no content | `epi telemetry enable` |

Messages say that something is waiting, not what. `epi approvals notify` lists all settings.

### An outside witness, for people who do not trust your server

The times in a record come from your own server. When an auditor, a partner bank or a customer needs
them from somebody else, let an outside witness write along. EPI Labs can be that witness once you
have bought EPI Approvals. Run this where your AI runs:

```
epi cloud login
```

It shows a short code to type in your account at [cloud.epilabs.org](https://cloud.epilabs.org).
From then on we sign a receipt for every line, and whoever opens a link that you share sees both
next to each other. Or they run a witness themselves (`epi witness serve`, free). Then set these two
instead:

```
EPI_WITNESS_URL=...
EPI_WITNESS_SECRET=...
```

On the command line `epi verify --witness-log` compares the two (for single decisions with an
`epi-recorder` newer than 4.13.1).

| It gets | It does not get |
|---|---|
| Name of the action, who decided, the decision, the times, and fingerprints of the request, the values and the signature | The question, the values, the reasons, the documents |

It is switched off until you set it. It works with the Python call, not with plain web requests yet.
When the witness cannot be reached, the action still runs, and the report waits on that computer
until `epi witness flush` sends it.

## Events for your log system

With `--log` the server prints one JSON line for each thing that happens, ready for Splunk,
Sentinel, Datadog or any other collector. To fetch them yourself:

```bash
epi approvals log --after 1200      # everything after event 1200; keep the last id you have
```

```json
{"id": 1201, "at": "2027-01-31T09:12:44.120000+00:00", "event": "person_removed", "person": "Tom Becker", "done_by": "Priya Nair", "software": null, "request": null, "detail": ""}
```

Worth an alert: `agent_stopped`, `agent_started`, `person_made_admin`, `agent_added`,
`company_sign_in_failed`, `exported`, `deleted`, `permission_ended` (an AI lost the right to act
alone).

## Back up, restore, update

```bash
umask 077        # nobody else on this machine may read the file
docker exec epi-approvals epi approvals backup - > approvals.zip
docker run -i --rm -v epi-approvals-new:/data --entrypoint epi epi-approvals approvals restore - < approvals.zip
```

The backup is complete while the server runs. It holds the server's own key and your documents,
so keep it as safe as the server: whoever has that key can write a false list of your approvers.

**To update,** make a backup as above. Then, in the folder with your `Dockerfile`:

```bash
docker tag epi-approvals epi-approvals:before      # keep the old version, to go back
docker build --no-cache --pull --secret id=install,src=install.txt -t epi-approvals .
docker rm -f epi-approvals                         # your data stays, it is in the volume
# Now the same "docker run" as the first time.
```

Without `--no-cache` Docker takes the old version again. The data is brought up to date by itself,
and the server is away for a few seconds. To go back, restore the backup into a new volume and run
`epi-approvals:before` with it.

**To watch it:** `GET /healthz` answers `{"ok": true}` when the server runs and can read its data.

## Questions your risk team will ask

| Question | Answer |
|---|---|
| Can EPI Labs see our data? | No. We have no access and receive nothing, unless you switch on [the outside witness](#an-outside-witness-for-people-who-do-not-trust-your-server) (fingerprints, names and times) or add a file to EPI Cloud yourself. |
| Can the AI approve itself? | No. An approval needs a signature from a person's device, and your AI's side checks it before the action runs. |
| Can we stop the AI at once? | Yes. Everyone who decides can, with one press. [Stop an AI](#stop-an-ai) says what that covers, and what not. |
| Can we require two people? | Yes, `people=2` at the action. Two different people sign, each on their own device. |
| Can an admin change a decision afterwards? | Not without it showing. Every decision is signed on the person's device, and anyone can check that with free, open-source software. |
| Whom do we have to trust? | Whoever controls the server: for the list of your approvers, for the times, and that no record is left out. They cannot sign for a person who is already on that list. |
| Does it say the decision was right? | No. It shows who decided what, on what information. Planted tests measure how well people catch mistakes. |
| Which rules does it help with? | You choose, and the report shows next to each rule what your own records say: the EU AI Act, California's rules for automated decisions, the guidance of the Reserve Bank of India, Singapore's MAS, the Financial Stability Board and FINRA, and the health insurance laws of Washington and California. It does not decide whether you meet them. |
| Does it measure our staff? | Yes. Admins see for each person how long they took, which documents they opened and which planted mistakes they caught. Tell people before you start. In some countries the works council has to agree first, in Germany under § 87 (1) no. 6 BetrVG. |
| May our customers' people sign? | Yes, with [a separate server for each customer](#if-your-customers-people-sign). |
| What happens when the licence ends? | Every page tells the admin, and it goes on for 14 days. After that no new requests; all records stay readable and can be downloaded. |
| And if EPI Labs is gone? | It goes on until your licence ends. Your records stay checkable for ever: the checker is open source. |
| SOC 2 or ISO 27001? | We have neither. Nothing of yours is on our systems, so most vendor questions become questions about your own server. |

## What it does not do yet

- One running copy, no automatic failover. A restart takes seconds; a restore takes minutes.
- People are added by hand (no SCIM). Leaving works by itself with company sign-in.
- Two kinds of rights, person and admin. No finer roles.
- Tested with 20,000 decisions on one server (slowest page 1.4 seconds). Tell us if you need more.

Questions: mohdibrahim@epilabs.org
