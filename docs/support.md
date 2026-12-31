# Customer support agent

State on 2026-12-31: runs locally on sample data with a scripted model. Nothing is sent, paid or deployed.

## What we automate

A customer sends a message about an order. The agent reads it, looks up the order and the policies, and
either answers, asks a person to approve, or hands over.

| Customer asks | Agent does | Person needed? |
|---|---|---|
| Where is my order? | Sends the status and tracking number, written by code | No |
| A policy question | Searches the policies and writes a reply | Yes, approves the reply |
| Refund or replacement | Checks the order and rules, proposes it | Yes, approves it |
| Complaint, legal threat, unclear | Hands the ticket to a person | Yes, takes over |

## Flow

```mermaid
flowchart TD
  C[File in support_inbox] --> E[Event: ticket id and sender's email]
  E --> A[Agent reads the message]
  A --> Q{What is needed?}
  Q -- order status --> S[send_status_reply] --> R[Reply recorded]
  Q -- policy question --> K[Search policies] --> W[Propose written reply] --> H{Person approves?}
  Q -- refund or replacement --> O[Check order and rules] --> P[Propose action] --> H
  Q -- complaint or unsure --> X[escalate_ticket]
  H -- yes --> D[Action runs]
  H -- no --> N[Nothing runs, the agent is told]
```

- The model chooses the steps. Code checks that the ticket and order belong to the sender, and checks the
  refund rules (delivered, within 7 days, not above the order total, one remedy per order).
- The confirmation to the customer after a refund is a written reply, so it needs a second approval.
- A rejection does not hand the ticket over by itself. Someone has to follow it up.

## How chat works

**There is no chat window or chat connection.** Each customer message is handled as one request:

| Field | Meaning |
|---|---|
| `event_id` | Unique per message, so a repeat is not processed twice |
| `session_id` | The ticket. Messages with the same id share the conversation history |
| `actor_id` | The customer's email address |
| `text_content` | The message |

So a follow-up is a new request with the same `session_id`. While an action waits for approval, the customer
gets nothing unless a reply is sent.

A live chat would still need:

1. A chat window on the client's site or app.
2. An API that signs the customer in and sets `actor_id` from the login, never from what they type.
3. A check that the conversation belongs to that customer. Today history is found by client and
   `session_id` only.
4. A way to show replies, including ones approved later, and to hand over to a person.
5. Tools that work without a ticket, or a ticket created for each chat.

Email or helpdesk tickets are the simpler first channel, because customers do not expect an instant answer.

## What exists and what does not

| Part | State |
|---|---|
| Agent pack, helpdesk and order tools, approval step | Built, sample data |
| Demo: `python -m scripts.demo_support` | Built, model choices scripted |
| Real model behaviour | Not tested |
| Support records and approvals on the dashboard | Built, not run against AWS |
| Sending tickets from `support_inbox/` to a deployed agent | Built, not run against AWS |
| Email ingestion of tickets | Not built |
| Real helpdesk, order system, email sending, chat | Not built |

## Running it

Steps are in [deploy-aws.md](deploy-aws.md), section 7.

## Later: email ingestion

Email would replace the folder: the sender becomes `actor_id` and the message becomes the ticket. It must
verify the sender (SPF and DKIM), and keep replies in the same `session_id` as the first email. The current
email adapter starts a new session for each message.

Code: `packs/customer_support/`, `mcp_servers/helpdesk/`, `mcp_servers/order_system/`,
`scripts/process_support_inbox.py`. Sample tickets are in `packs/customer_support/sample_tickets/`.
