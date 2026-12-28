"""Write the three sample invoices to ./inbox. Pass your PO numbers if Zoho numbered them differently.

    python -m scripts.make_sample_invoices --po PO-00001 PO-00002 PO-00003
"""

import argparse
from datetime import date
from pathlib import Path

BHARAT = "Bharat Fasteners Pvt Ltd   GSTIN 27AABCB1234F1Z8"
DECCAN = "Deccan Packaging LLP   GSTIN 29AAGFD5678K1ZS"

parser = argparse.ArgumentParser()
parser.add_argument("--po", nargs=3, default=["PO-1001", "PO-1002", "PO-1003"],
                    metavar=("BHARAT_1000", "DECCAN_500", "BHARAT_2000"))
args = parser.parse_args()

# file, vendor, invoice number, PO, lines (sku, name, quantity, rate), freight
INVOICES = [
    ("invoice_BF-101.txt", BHARAT, "BF/24-25/101", args.po[0],
     [("BOLT-M8", "M8 hex bolt", 1000, 4.5), ("NUT-M8", "M8 hex nut", 1000, 1.5)], 200),
    ("invoice_BF-102.txt", BHARAT, "BF/24-25/102", args.po[2],
     [("BOLT-M8", "M8 hex bolt", 2000, 4.5), ("NUT-M8", "M8 hex nut", 2000, 1.5)], 300),
    ("invoice_DP-778.txt", DECCAN, "DP-778", args.po[1], [("CARTON-L", "Large corrugated carton", 500, 45.0)], 500),
]

folder = Path(__file__).resolve().parents[1] / "inbox"
folder.mkdir(exist_ok=True)
for name, vendor, number, po, lines, freight in INVOICES:
    subtotal = sum(q * r for *_, q, r in lines)
    tax = round(subtotal * 0.18, 2)
    text = ["TAX INVOICE", vendor, f"Invoice No: {number}     Date: {date.today()}     PO: {po}"]
    text += [f"{sku}  {item}   Qty {q}   Rate {r:.2f}   Amount {q * r:.2f}" for sku, item, q, r in lines]
    text += [f"Freight {freight:.2f}", f"IGST 18% {tax:.2f}", f"TOTAL INR {subtotal + freight + tax:.2f}"]
    (folder / name).write_text("\n".join(text) + "\n")
    print(f"wrote inbox/{name}: total {subtotal + freight + tax:,.2f}")
