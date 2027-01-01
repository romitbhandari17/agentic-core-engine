# Email intake: setup guide

Invoices, rate cards, policies and support tickets can arrive by email. The client's mailbox keeps working
as before; a **copy** is forwarded to an address that our system receives.

State on 2026-12-31: tested offline only. Not yet deployed or run with a real email.

**Contents:** [1. How it works](#1-how-it-works) · [2. Before you start](#2-before-you-start) ·
[3. Our configuration](#3-our-configuration) · [4. DNS at the client](#4-dns-at-the-client) ·
[5. Mail forwarding](#5-mail-forwarding) · [6. Shared addresses](#6-shared-addresses) ·
[7. Test](#7-test) · [8. Troubleshooting](#8-troubleshooting) · [9. Turn it off](#9-turn-it-off) ·
[10. Security and limits](#10-security-and-limits) ·
[11. Our setup: appicenter.in](#11-our-setup-appicenterin)

## 1. How it works

```
Sender ──► accounts@acme.com  (the client's mailbox, unchanged)
                 └─ forwards a copy ──► invoices@ap.acme.com ──► Amazon SES ──► S3 ──► router
                                                                                        ├─ invoice, ticket ──► agent ──► dashboard
                                                                                        ├─ rate card, policy ──► a person ──► Knowledge Base
                                                                                        └─ any doubt ──► a person
```

`ap.acme.com` is a subdomain used only for this. Nobody creates a mailbox or password for its addresses.

| Email | What happens |
|---|---|
| Invoice from an allowed, verified sender | Processed by the accounts payable agent |
| Customer message to the support address | Processed by the support agent; replies stay in one conversation |
| Rate card or policy | Waits for approval on the dashboard, always |
| Unknown sender, unverified sender, spam, unclear type, unreadable | Waits on the dashboard |
| Virus | Rejected |
| Subject matches no filter, and every agent on the address has one | Ignored and deleted |

## 2. Before you start

| Who | Does |
|---|---|
| Us | Deploy, give the client the DNS records, test |
| Client's DNS administrator | Adds two records (section 4) |
| Client's email administrator | Forwards a copy of the mail (section 5) |
| Client's approvers | Watch the dashboard and decide |

Collect this from the client in one go:

- [ ] The subdomain to use, for example `ap.acme.com`. It must have no mail or website of its own.
- [ ] Where their DNS is managed, and who can change it
- [ ] Email system (Microsoft 365, Google Workspace, Hostinger or other) and who administers it
- [ ] Mailboxes to forward, and what arrives in each
- [ ] Senders to allow: vendor domains, and who may send rate cards and policies
- [ ] Subject words their senders use, if an address is shared

On our side, the stack must be deployed with `agent_image_uri` set, in a region where SES receives email
(`us-east-1` does; check the AWS list for others).

## 3. Our configuration

1. Check whether the AWS account already receives email:

   ```bash
   aws ses describe-active-receipt-rule-set --region us-east-1
   ```

   If it shows a rule set, set `email_rule_set_name` to its name. Without that, ours becomes the active set
   and **their existing email receiving stops**.

   If an earlier apply already made our set active, switching to theirs removes ours, which can leave **no**
   set active. After applying, run:

   ```bash
   aws ses set-active-receipt-rule-set --rule-set-name <their-rule-set> --region us-east-1
   aws ses describe-active-receipt-rule-set --region us-east-1 --query Metadata.Name
   ```

2. In the client's tfvars:

   ```hcl
   email_ingest_enabled = true
   email_domain         = "ap.acme.com"

   email_addresses = {
     invoices  = "invoices@ap.acme.com"
     documents = "policies@ap.acme.com"
     # support = "help@ap.acme.com"      # needs customer_support in enabled_packs
   }

   email_allowed_senders = {
     invoices  = ["@bharatfasteners.com", "@deccanpackaging.com"]
     documents = ["finance.head@acme.com"]
   }
   ```

| Setting | Meaning | Default |
|---|---|---|
| `email_addresses` | Keys `invoices`, `documents`, `support` | none |
| `email_allowed_senders` | Addresses or `@domains` per key. Empty holds all invoices and documents; support accepts anyone | empty |
| `email_subject_filters` | Allowed subjects per key (section 6) | all |
| `email_keywords` | Words that decide the document type | see below |
| `email_require_dmarc` | Hold senders that cannot be verified | `true` |
| `email_rule_set_name` | An existing active SES rule set | create our own |
| `email_create_identity` | `false` if the domain is already verified in this account and region | `true` |

```hcl
email_keywords = {
  invoice   = ["invoice", "tax invoice", "bill"]
  rate_card = ["rate card", "price list"]
  sop       = ["sop", "policy", "procedure", "faq"]
}
```

A type you list replaces its default words. The type comes from the subject, then attachment names, then
the body. If those are unclear, the AI model reads a PDF or text attachment.

3. If you use the operator role, update the bootstrap CloudFormation stack with
   `infra/bootstrap/bootstrap-tfe-role.yml`. The deploy role needs that update too.
4. Commit, push and apply. Then print the records for the client:

   ```bash
   terraform -chdir=infra output email_dns_records
   ```

## 4. DNS at the client

### 4.1 Find where the DNS is managed

```bash
dig +short NS acme.com          # Windows: nslookup -type=NS acme.com
```

The names in the answer show the provider, for example `awsdns` (Route 53), `cloudflare` or
`domaincontrol` (GoDaddy). Records must be added there, which may not be where the domain was bought.

Check that the subdomain is free. Both commands should return nothing:

```bash
dig +short MX ap.acme.com
dig +short CNAME ap.acme.com
```

### 4.2 The two records

| Type | Name (full) | Value | Priority |
|---|---|---|---|
| TXT | `_amazonses.ap.acme.com` | the token from our output | none |
| MX | `ap.acme.com` | `inbound-smtp.us-east-1.amazonaws.com` | `10` |

**Never change the MX record of `acme.com` itself.** That would stop their normal email.

`email_domain` must be the **subdomain**. If it is set to `acme.com`, the output asks for the Amazon MX
record on the main domain, and mail stops reaching their inboxes. The subdomain does not need to exist
first: adding its MX record creates it. MX priority does not copy mail to two places; only one server
receives it.

Most providers add the domain to the name for you. In a zone for `acme.com`, enter `_amazonses.ap` and
`ap`, not the full names, or you get `ap.acme.com.acme.com`.

### 4.3 By provider

Menu names change from time to time.

| Provider | Where | Notes |
|---|---|---|
| AWS Route 53 | Hosted zones → `acme.com` → Create record | MX value is `10 inbound-smtp.us-east-1.amazonaws.com` in one field; keep the quotes on TXT |
| Cloudflare | `acme.com` → DNS → Records → Add record | Priority has its own field. Turn **Email Routing** off for the subdomain if on |
| GoDaddy | Domain → DNS → Add New Record | Names `_amazonses.ap` and `ap`; priority has its own field |
| Hostinger | hPanel → Domains → Manage → DNS / Nameservers → Manage DNS records | Names `_amazonses.ap` and `ap`, not `@`; priority has its own field |
| cPanel | Zone Editor → Manage | Use "Add Record", not "Email Routing" |
| Others | DNS or zone editor | Same two records |

**Hostinger:** its DNS screen works only if the domain uses Hostinger's nameservers (section 4.1). Otherwise add
the records at the provider whose nameservers it uses. Delete any other MX record on `ap`, and leave the MX
records of `acme.com` alone.

If `_amazonses.ap` already has a TXT value, add ours beside it. Do not replace it.

### 4.4 Check the records

Changes usually appear within minutes, and can take up to 72 hours.

```bash
dig +short MX ap.acme.com                  # 10 inbound-smtp.us-east-1.amazonaws.com.
dig +short TXT _amazonses.ap.acme.com      # "the token"
aws ses get-identity-verification-attributes --identities ap.acme.com --region us-east-1
```

The last command should show `"VerificationStatus": "Success"`.

### 4.5 Can their senders be verified?

We trust a sender only if the email passes DMARC. Check each important sender's domain:

```bash
dig +short TXT _dmarc.bharatfasteners.com
```

An answer starting `v=DMARC1` is good. **No answer means their emails will be held** for a person each
time. Ask the sender to publish DMARC. Turning off `email_require_dmarc` lets anyone who fakes their
address through, so avoid it.

## 5. Mail forwarding

Rules for every system:

- Forward a **copy** and keep the original in their inbox.
- Use automatic forwarding, redirect or BCC. The **Forward button** replaces the sender's address with
  theirs, and the email will be held.

### 5.1 Microsoft 365

1. **Allow external forwarding** for that mailbox. In Microsoft Defender
   (<https://security.microsoft.com/antispam>), create an outbound spam policy for the mailbox and set
   automatic forwarding to **On**. Scope it to that mailbox only. A bounce with `5.7.520` means this step is
   missing.
2. **Forward**, using one of:
   - All mail: Exchange admin center → Recipients → Mailboxes → the mailbox → Manage email forwarding.
     Enter the new address and keep "deliver to both".
   - Only some subjects: Exchange admin center → Mail flow → Rules. Condition: recipient is the mailbox
     and the subject includes your words. Action: add the new address as **Bcc**.

An external address may need to exist as a **mail contact** before it can be selected.

### 5.2 Google Workspace and Gmail

1. A Workspace administrator checks that users may forward (Admin console → Gmail → automatic forwarding).
   A change can take up to 24 hours.
2. In the mailbox: Settings → Forwarding and POP/IMAP → Add a forwarding address.
3. Google sends a confirmation to the new address. On our dashboard it appears under **held emails**. Open
   "whole email", use the code or link, then press Reject to clear it.
4. Choose "keep Gmail's copy in the inbox". For only some subjects, create a filter with the subject words
   and the action "Forward it to".

### 5.3 Hostinger email

1. hPanel → Emails → choose the domain → **Forwarders** → Create a forwarder, from their mailbox to the new
   address.
2. Keep **"Save copies of forwarded emails"** on. If it is off, the mail is deleted from their mailbox after
   forwarding.
3. Hostinger sends a verification link to the new address. Open it to finish:
   - **Invoices or documents address:** the email is held on the dashboard. Open "whole email", click the
     link, then press Reject.
   - **Support address, or a subject filter that does not match it:** it may be processed as a ticket or
     ignored. Set up the forwarder to the invoices address first, or ask us to fetch the link from the
     `raw/` folder of the mail bucket.

For only some subjects, a Hostinger Webmail filter with "Send copy to" can be used instead. Forwarders have
limitations listed in
[Hostinger's help](https://www.hostinger.com/support/email-forwarding-known-limitations-and-alternatives/),
so send a test email and check that it is not held as unverified.

### 5.4 Other systems

Use a server-side redirect or BCC rule, not a rule in Outlook or another program that must be running.

## 6. Shared addresses

### 6.1 One address for invoices and support

```hcl
email_addresses       = { invoices = "hello@ap.acme.com", support = "hello@ap.acme.com" }
email_subject_filters = { invoices = ["invoice", "bill"] }
```

| Subject | Goes to |
|---|---|
| Contains a word from one agent's filter | That agent |
| Matches no filter, and one agent has no filter | The agent without a filter |
| Matches both, or neither agent has a filter | Held: you choose on the dashboard |
| Matches nothing, and every agent has a filter | Ignored and deleted |

Filters match text anywhere in the subject, ignoring case, so `bill` also matches "billing". A customer who
writes "invoice" in the subject is read as an invoice; it is held, and you can send it to support.

### 6.2 An address another app already uses

- **A mailbox the other app reads:** forward only the emails with your subject. This is the best option.
- **An address that already receives through SES in the same account:** set `email_rule_set_name`, so our
  rule is added to theirs, and `email_subject_filters`, so we take only ours. Set
  `email_create_identity = false`. The other app will still receive our emails and must ignore them. Its
  rule must not stop processing before ours runs.

## 7. Test

Start `python -m scripts.dashboard`, then work down the list. Use a test Zoho organization: a clean invoice
up to 10,000 creates a real bill without approval.

| # | Do | Expect |
|---|---|---|
| 1 | Email an invoice from an allowed sender, directly to the new address | A run under Accounts payable |
| 2 | Email the same kind of invoice to the client's mailbox | The same, and the original stays in their inbox |
| 3 | Send from an address not on the list | Held: sender is not on the allowed list |
| 4 | Send a rate card | Held until approved; then searchable |
| 5 | Send a support question | A run under Customer support |
| 6 | Reply to that email thread | The same ticket |
| 7 | Send a subject that matches nothing (shared address with filters) | Nothing appears |

Support orders are samples. To test a refund, put your address on an order in
`mcp_servers/order_system/fixtures.json` and rebuild the images.

## 8. Troubleshooting

| Symptom | Check |
|---|---|
| Sender gets a bounce | MX record (4.4); the address is in `email_addresses`; the rule set is active |
| Nothing appears, no bounce | S3 bucket `agent-os-<client>-mail-<account>` under `raw/`; then log group `/aws/lambda/agent-os-<client>-mail` |
| Direct email works, forwarded does not | Forwarding rule; Microsoft bounce `5.7.520` |
| Held: sender is not on the allowed list | Add the sender, or the person used the Forward button |
| Held: the sender could not be verified | Sender has no DMARC (4.5), or a mail filter changed the message |
| Held: could not tell what this is | Add their words to `email_keywords`, or a clearer subject |
| Held: an attachment is too large to read | PDF and text up to 4.5 MB, images up to 3.75 MB |
| Failed | Read the reason, fix it, then approve again on the dashboard |
| Held list is empty on the dashboard | Operator role: update the bootstrap stack |

A bounce goes to the sender or to the forwarding mailbox, so ask the client to check both.

## 9. Turn it off

1. Remove the forwarding rule at the client.
2. Ask them to delete the MX and TXT records.
3. Set `email_ingest_enabled = false` and apply.

Step 3 deletes the stored emails and the held list. With `deletion_protection = true`, empty the mail
bucket first. Do the steps in this order, or senders get bounces.

## 10. Security and limits

- Stored emails are encrypted with the client's key, in the client's account. They are kept until removed by
  hand or the stack is destroyed.
- A sender who passes DMARC is who they say they are, not necessarily honest. Open attachments before
  approving, and never open one you do not expect.
- Anyone can email the support address. Each verified message costs a model run.
- Nobody is notified about held or failed emails. Someone has to check the dashboard.
- Support replies are only recorded. Nothing is sent to the customer.
- Support orders are sample data, so a real customer's order will not be found.
- Rate cards and policies added by email go to the accounts payable documents only. Load support policies
  with `scripts/load_support_policies.sh`.
- Invoices: PDF, PNG, JPG or text.

## Sending dispute emails

Approving a dispute on the dashboard sends it through SES. With `email_send_from` unset, it is only saved
as a draft. Customer support replies are not sent.

### Settings (tfvars)

| Setting | Meaning |
|---|---|
| `email_send_from` | Sender. Its address or domain must be verified in SES |
| `email_reply_to` | Where vendors' replies go. Leave out if the sender is a real mailbox |
| `email_test_recipient` | While set, **every** email goes here and vendors get nothing |

**Best:** one real mailbox on your own domain for both sending and replies, such as `accounts@acme.com`:

```hcl
email_send_from = "accounts@acme.com"
```

| Sender | Use it? |
|---|---|
| A real mailbox on your own domain | Yes. Replies arrive there |
| An address on the receiving subdomain, such as `accounts@ap.acme.com` | Only with `email_reply_to`, as no mailbox sits behind it |
| A Gmail or other free address | No. Likely rejected or marked as spam |

### Set up

1. SES console, **Identities**: verify the sending domain, with DKIM (adds DNS records). Verifying only the
   one address by its link is enough for testing.
   A verified **domain** covers every address on it, so addresses need no verification of their own. A
   verified **email address** covers only that address.
2. A new SES account can send only to verified addresses. Verify the test recipient; request **production
   access** (SES, Account dashboard) before writing to real vendors.
3. Add the settings, push, build both images if the code changed, and apply.
4. Approve a dispute, then check the inbox and spam folder. Activity shows where it was sent, or why not.

### Before real vendors

- Production access granted, DKIM and DMARC records in place.
- `email_test_recipient` removed.
- Pending approvals from testing rejected: approving them would send them.
- In `private` network mode, SES needs internet access (NAT).

## 11. Our setup: appicenter.in

`info@appicenter.in` is a Hostinger mailbox. Another app (`agentic-reconciliation-workflow`) already gets a
copy of it. This app gets a second copy.

```
info@appicenter.in ──► Hostinger inbox
                   ├──► recon-ingest-appicenter-e6d57f@ingest.appicenter.in   ──► other app
                   └──► agentos-appicenter-9610d054@agentos.appicenter.in           ──► this app
```

People write only to `info@appicenter.in`. The other two addresses are not mailboxes, and mail sent to them
directly never appears in an inbox. The part before `@` can be anything, as long as the tfvars and the
forwarder match. The random ending makes it harder to guess; it is not a password, so do not publish it.

### 11.1 DNS at Hostinger

| Name | Type | Value | Priority | Purpose |
|---|---|---|---|---|
| `@` | MX | `mx1.hostinger.com` | 5 | The inbox |
| `@` | MX | `mx2.hostinger.com` | 10 | The inbox, backup |
| `ingest` | MX | `inbound-smtp.us-east-1.amazonaws.com` | 10 | Other app, leave as it is |
| `agentos` | MX | `inbound-smtp.us-east-1.amazonaws.com` | 10 | This app |
| `_amazonses.agentos` | TXT | token from our Terraform output | | This app |

There must be **no Amazon MX record on `@`**. On 2026-12-31 there was one, and the Hostinger records were
missing. Fix that first. Also check Hostinger's **Emails → DNS settings** for missing SPF or DKIM records.

### 11.2 tfvars

```hcl
email_ingest_enabled = true
email_domain         = "agentos.appicenter.in"
email_rule_set_name  = "customer-reconcilition-automation-dev" # the other app's; spelled this way

email_addresses = {
  invoices = "agentos-appicenter-9610d054@agentos.appicenter.in"
  support  = "agentos-appicenter-9610d054@agentos.appicenter.in"
}

email_subject_filters = {
  invoices = ["invoice", "bill"]
  support  = ["support", "order"]
}
```

Keep `email_keywords` and `email_allowed_senders` as they are.

The other app keeps its own SES identity (`ingest.appicenter.in`), so changing our domain does not affect
it. Switch its rule set on again after applying (section 3).

### 11.3 Hostinger forwarder

Keep the other app's forwarder. Add a second one, after the `agentos` records and the apply:

| Field | Value |
|---|---|
| Forward from | `info@appicenter.in` |
| Forward to | `agentos-appicenter-9610d054@agentos.appicenter.in` |
| Save copies of forwarded emails | On |

Whether Hostinger allows two forwarders on one mailbox is not yet confirmed. Its verification link arrives
at the new address. With the subject filters above it matches nothing and is ignored, so remove the
`support` filter and add `support = ["none@example.com"]` to `email_allowed_senders` while verifying: the
mail is then held on the dashboard. Restore both afterwards.

### 11.4 What each email does in this app

| Email to `info@` | This app |
|---|---|
| Subject has "invoice" or "bill", allowed sender | Processed. A clean invoice up to 10,000 **creates a real Zoho bill without approval** |
| Subject has "invoice" or "bill", other sender | Held |
| Subject has "support" or "order", verified sender | Support ticket |
| Matches words for both | Held: you choose |
| Anything else | Ignored by this app; still in the inbox and sent to the other app |

A customer who writes only "Damaged kettle" is ignored with these words, so choose words that fit the
senders. Without a `support` filter, every other email, newsletters included, becomes a ticket.

Both apps receive the same invoices. **Decide which one creates the bill** before using real ones.

### 11.5 Forwarded mail and sender checks

The other app's Terraform notes that mail forwarded by Hostinger failed sender checks. We hold anything that
fails DMARC. If the first forwarded test is held as "the sender could not be verified", check the email's
headers before changing `email_require_dmarc`.
