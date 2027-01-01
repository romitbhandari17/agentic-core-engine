# How the agents work, and where AI is used

## In short

| Agent | Who decides the next step |
|---|---|
| **Accounts payable** (invoices) | **Python rules first.** The AI model only when the rules are not sure |
| **Customer support** (tickets) | **The AI model, every step.** It has no Python rules yet |

In both, Python code controls what the AI may do: which tools it can call, which actions need approval,
and what gets recorded.

## What "thinking" means here

The engine works in a loop: decide the next step, run it, look at the result, repeat (at most 12 steps).

- **Rules:** `workflow.py` picks the step with ordinary `if` statements. Same input, same result.
- **AI:** the model reads everything so far and picks a tool, following the instructions in
  `prompts/system.md`. This is the "thinking".

The model never touches Zoho or the database itself. It asks for a tool, and the engine decides whether to
run it.

Both agents use Amazon Nova Lite, for reasoning (primary model) and for reading documents (extraction
model).

## Accounts payable

| Step | Done by | AI used? |
|---|---|---|
| Read the invoice | Python, if it is a text file in the expected layout | Only for PDFs, images and other layouts |
| Get purchase order, goods receipt, vendor | Python | No |
| Find the rate card | Python searches the Knowledge Base | Embeddings only, to search |
| Read the agreed prices | Python | No |
| Compare invoice, order, receipt and price | Python (`match_invoice`) | No. The AI never does the arithmetic |
| Create the bill, or draft the dispute email | Python | No |
| Decide if approval is needed | Python | No |

So a clean text invoice needs **no reasoning call at all**.

**Auto-approval:** a bill is created without asking only if it matches cleanly, is at most 10,000 and the
price differs by no more than 1%. Dispute emails always need approval.

### When the AI takes over

The rules hand over, and the model finishes that invoice, when:

- the invoice is missing its number, PO number, GSTIN or a product code, or cannot be read reliably
- there is not exactly one attachment in the request
- a product code on the invoice is not on the purchase order
- the rate card mentions a product but its price cannot be read safely
- a Zoho or other tool call returns an error

**A wrong PO number causes this.** The product codes do not match the order, so the AI is asked to sort it
out. If "AI calls" on the dashboard is above 0 for a simple invoice, check the list above.

## Customer support

| Step | Done by | AI used? |
|---|---|---|
| Understand the ticket | AI model | Yes |
| Choose what to look up or do | AI model | Yes |
| Write the order status reply | Python, from order data | No, but the AI decided to send it |
| Write any other reply | AI model | Yes |
| Check refund eligibility (delivered, within 7 days) | Python | No |
| Limit the refund to the order total, one remedy per order | Python | No |
| Hand over to a person | AI model decides | Yes |

**Needs approval:** refunds, replacements and any reply the AI wrote. Order status replies and handovers
happen without approval.

Helpdesk and order data are samples: replies are recorded, not sent, and no money moves.

## Incoming email

Python routes by address, subject and sender. To tell an invoice from a rate card or policy it uses
keywords first, and asks the AI only if they are unclear. If still unsure, a person decides. Rate cards and
policies always need approval.

## Why invoices use rules first

| Rules | AI |
|---|---|
| Same answer every time | Can vary |
| No model cost | Paid per token |
| Only handles what was written for | Handles unusual layouts and wording |

## Making customer support rules-first (not built)

Add `packs/customer_support/workflow.py`, as the invoice agent has:

1. Python spots an order status question with an order number, and replies with no AI call.
2. Python spots a damaged item with an order number, searches the policy, checks eligibility and proposes
   the refund or replacement.
3. Everything else, including complaints and unclear wording, goes to the AI as today.

The risk is reading a customer's wording wrongly, for example treating a complaint as a status question. So
the rules should act only on clear cases.
