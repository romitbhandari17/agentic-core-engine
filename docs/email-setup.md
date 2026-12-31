# Email intake

Invoices, rate cards, policies and support tickets can arrive by email. The client's mailbox keeps working
as before; a **copy** is forwarded to an address that our system receives.

State on 2026-12-31: built and tested offline. Not yet deployed or run with a real email.

## How it works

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
| Unknown sender, unverified sender, spam, unclear type, unreadable attachment | Waits on the dashboard |
| Virus | Rejected |
| Subject does not match the filter | Ignored and deleted |

Two settings look at words, and both are optional:

| Setting | What it decides | Default |
|---|---|---|
| `email_subject_filters` | **Allowed subjects**: which emails an address takes, and which agent gets them | All subjects |
| `email_keywords` | The **type** of a document: invoice, rate card or SOP | See below |

```hcl
email_keywords = {
  invoice   = ["invoice", "tax invoice", "bill"]
  rate_card = ["rate card", "price list"]
  sop       = ["sop", "policy", "procedure", "faq"]
}
```

These are the defaults. A type you list replaces its default words; the others keep theirs.

The type comes from the subject, then attachment names, then the body. If those are unclear, the AI model
reads a PDF or text attachment. "Verified" means the email passed DMARC.

## What the client does

Ask for these first:

- Who manages their DNS, and who administers their email.
- The mailboxes to forward, and which senders to allow.

1. **Add the DNS records** we give them (from our Terraform output) where their domain is managed:

   | Record | Name | Value |
   |---|---|---|
   | TXT | `_amazonses.ap.acme.com` | the token in the output |
   | MX | `ap.acme.com` | `10 inbound-smtp.us-east-1.amazonaws.com` |

   Only the subdomain changes. **Do not change the MX record of `acme.com`**, or their normal email stops.

2. **Forward a copy, and keep the original.** Use automatic forwarding or redirect, not the Forward button,
   which replaces the sender's address with theirs.

   - **Microsoft 365:** an inbox or mail flow rule that *redirects* or *BCCs* to the new address, with the
     original still delivered. External forwarding is often blocked by default; an administrator must allow
     it for this address.
   - **Google Workspace / Gmail:** add the forwarding address and keep a copy in the inbox, or use a filter.
     Google sends a confirmation code to the new address: it appears on our dashboard under held emails.

3. **Send one test email** with an attachment and check that it stays in their inbox and appears on the
   dashboard.

## One address for invoices and support

Give both the same address and set the words that mark invoices. Everything else goes to support:

```hcl
email_addresses = {
  invoices = "hello@ap.acme.com"
  support  = "hello@ap.acme.com"
}

email_subject_filters = {
  invoices = ["invoice", "bill"]
}
```

| Subject | Goes to |
|---|---|
| Contains a word from one agent's filter | That agent |
| Matches no filter, and one agent has no filter | The agent without a filter |
| Matches both, or neither agent has a filter | Held: you choose on the dashboard |
| Matches nothing, and every agent has a filter | Ignored and deleted |

A customer who writes "invoice" in the subject is read as an invoice. Their address is not on the invoice
list, so it is held, and you can send it to support.

## Can we share an address that another app already uses?

Yes, if the two apps' emails can be told apart, for example by subject.

- **The address is a mailbox the other app reads.** Forward with a rule that matches your subject, so only
  those emails come to us. The mailbox and the other app are unaffected. This is the best option.
- **The address already receives through Amazon SES in the same AWS account.** Set
  `email_rule_set_name` to the active rule set, so our rule is added to it and nothing is replaced. Set
  `email_subject_filters`, so we take only our subjects and delete our copy of the rest. If the domain is
  already verified there, set `email_create_identity = false`. The other app will still receive our emails,
  so it must ignore them. Its rule must not stop processing before ours runs.

Subject filters match text anywhere in the subject, ignoring case. If every agent on the address has a
filter, an email with a mistyped subject is
ignored with no trace in our system, so agree on the words with the senders.

## What we do

1. In the client's tfvars:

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

   # Only for a shared address:
   # email_subject_filters = { invoices = ["invoice"] }
   # email_rule_set_name   = "their-active-rule-set"
   ```

2. Apply. The agent image must already be set. Then `terraform -chdir=infra output email_dns_records` and
   send those records to the client.
3. If you use the operator role on your laptop, update the bootstrap CloudFormation stack with
   `infra/bootstrap/bootstrap-tfe-role.yml`, or held emails will not show on the dashboard.
4. Run `python -m scripts.dashboard`. Held emails appear with their attachments and Approve or Reject
   buttons.

To test on your own domain, add your address to the allowed senders and email an invoice to the address.

## Limits

- Rate cards and policies added by email go to the accounts payable documents only. Load support policies
  with `scripts/load_support_policies.sh`.
- Invoices: PDF, PNG, JPG or text. PDF and text up to 4.5 MB, images up to 3.75 MB.
- Support replies are still only recorded. Nothing is sent to the customer.
- Support orders are sample data, so a real customer's order will not be found.
- Anyone can email the support address. Each verified message costs a model run.
- Stored emails are kept until removed by hand or the stack is destroyed.
- Nobody is notified about held or failed emails. Someone has to check the dashboard.
- SES receives email only in some AWS regions; `us-east-1` is one.
