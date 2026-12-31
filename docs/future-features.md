# Future features

Ideas to revisit. **Nothing here is built unless it says so.**

## Automatic email ingestion

**Built (ADR-042), not yet run in AWS. Current behaviour and settings are in [email-setup.md](email-setup.md); the
design below is the original note.**

Invoices, rate cards and SOPs arrive by email and are processed without anyone running a script.
`core/channels/email_adapter.py` already turns an email into an agent request, but nothing calls it yet.

### Flow

```
Vendor ──► accounts@acme.com ──► stays in the client's inbox
                             └─► copy forwarded to invoices@ap.acme.com
                                   │
                                   ▼
                  Amazon SES ──► S3 ──► router Lambda
                                          ├─ invoice        ──► agent ──► dashboard
                                          ├─ rate card, SOP ──► approval ──► Knowledge Base
                                          └─ not sure       ──► held for a person
```

SES is Amazon's mail server in the client's AWS account. `invoices@ap.acme.com` is not a mailbox: nobody
creates it and it has no password.

**Forwarding (recommended).** Vendors keep the address they know, and the client keeps every email. The
forwarding rule must keep a copy. Their IT may need to allow external forwarding. If vendors write to
`ap.acme.com` directly instead, the email does not reach the client's inbox.

### Client settings in tfvars

No settings screen is needed. These variables do not exist yet.

```hcl
email_ingest_enabled = true

email_addresses = {
  invoices  = "invoices@ap.acme.com"
  documents = "policies@ap.acme.com"
}

email_allowed_senders = {
  invoices  = ["@bharatfasteners.com", "@deccanpackaging.com"]
  documents = ["finance.head@acme.com"]
}

email_keywords = {
  invoice   = ["invoice", "tax invoice", "bill"]
  rate_card = ["rate card", "price list"]
  sop       = ["sop", "policy", "procedure"]
}
```

### Classifying

1. Rules: subject, attachment name, then body against the keywords.
2. The AI model, reading the first page of the attachment, if the rules are unclear.
3. Still unsure or conflicting: hold for a person.

### Changes needed

| Area | Change |
|---|---|
| New Terraform module `email` | SES domain identity and receipt rules, S3 location, permissions (KMS key must allow SES), router Lambda, failure alarm |
| `variables.tf`, client tfvars | The settings above |
| `core/channels/` | Router: check sender, SPF, DKIM and virus results, classify, route |
| Documents | Run the upload, labelling and sync of `scripts/ingest_documents.py` inside AWS |
| Dashboard | List of held emails and documents, with Approve and Reject |
| `workflow.py` | Read real PDF and Excel rate cards; today a simple table is expected |

### What the client does

Add the records from our Terraform outputs at their DNS provider (where the domain is managed):

| Record | Name | Value |
|---|---|---|
| CNAME (three, DKIM) | given by SES | given by SES |
| MX | `ap.acme.com` | `10 inbound-smtp.us-east-1.amazonaws.com` |

Then add the forwarding rule. Use a subdomain so their normal email is not affected.

### Risks and checks

- **Never auto-ingest rate cards or SOPs.** A sender can be faked, and a false rate card would raise the
  prices the agent accepts. Require approval.
- **Forwarded mail** may show the client's mailbox as sender or fail sender checks. Test with a real
  forwarded email before relying on the allowed-senders list.
- **Only one SES receipt rule set** can be active per region. If the client already has one, add to it.
- **Size:** the adapter skips attachments over 4.5 MB. Those must be held, not silently dropped.
- **Testing** needs a domain whose DNS we can edit.

### Order

1. Invoices by email, from allowed senders
2. Rate cards and SOPs, with approval
3. A settings screen (needs the hosted UI with sign-in, also not built)

**To decide first:** can the client add the MX record and forward mail? If we must read their Outlook or
Gmail mailbox directly, the design is different.
