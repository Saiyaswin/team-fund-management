"""Presentation and boundary conversion for primary history forms."""
from datetime import UTC, date, datetime
import hashlib
import hmac
import re

from . import history as h

AMOUNTS = {"total_paid","rate","amount","monthly_total","agreed_interest","principal","interest"}
LABELS = dict(total_paid="Total Paid",paid_day="Actual repayment date",paid_method="Repayment method",
              paid_reference="Repayment reference",member="Member",day="Date",start="First contribution month",last="Last eligible month",
              end="Leaving date",status="Contribution eligibility",rate="Monthly contribution",amount="Amount",
              method="Payment method",reference="Transaction reference",remarks="Notes",evidence="Evidence notes",
              original="Related record",replaces="Period to correct",reason="Reason for change",
              months="Contribution months",monthly_total="Workbook monthly total",interest_rate="Agreed interest rate (%)",
              calculation="How interest was agreed",agreed_interest="Total interest agreed",maturity="Due date",
              intermediary="Received on behalf of borrower by",principal="Principal repaid",interest="Interest received",
              category="Category",description="Description",responsible="Person responsible",donor="Donor name",
              purpose="Donation purpose",actor="Recorded by",entered="Recorded on",journal="Receipt",kind="Type")
METHODS = {"CASH":"Cash","UPI":"UPI","BANK_TRANSFER":"Bank transfer","UNKNOWN":"Unknown · awaiting allocation"}
TITLES = dict(membership="Membership",contribution="Contributions",loan="Loans",repayment="Repayments",
              expense="Expenses",donation="Donations",income="Other income",reconcile="Reconciliation",
              audit="Activity",opening="Opening balance",allocate="Assign payment",reverse="Reverse a record")


def rupees(value):
    if value in (None,""):
        return ""
    if not re.fullmatch(r"[0-9]{1,14}",str(value)):
        return str(value)
    whole,fraction=divmod(int(value),100)
    return f"{whole}.{fraction:02}"


def money(amount):
    value,tail=divmod(abs(int(amount)),100)
    digits=str(value)
    groups=[digits[-3:]]
    for i in range(len(digits)-3,0,-2):
        groups.insert(0,digits[max(0,i-2):i])
    return ("−" if amount<0 else "")+"₹"+",".join(groups)+f".{tail:02}"


def day_label(value):
    return date.fromisoformat(value).strftime("%d %B %Y")


def indian(value):
    if not value:
        return "—"
    if isinstance(value,str):
        try:
            if len(value)==7:
                return date.fromisoformat(value+"-01").strftime("%b %Y")
            value=date.fromisoformat(value) if len(value)==10 else datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value,datetime):
        if value.tzinfo is None:
            value=value.replace(tzinfo=UTC)
        return value.astimezone(h.fund.IST).strftime("%d %b %Y, %I:%M %p IST")
    return value.strftime("%d %b %Y")


def amount(value):
    value=value.strip()
    if not value:
        return ""
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?",value):
        # Keep the input editable in the encrypted draft. Never interpret it as paise.
        return "invalid:"+value
    major,_,minor=value.partition(".")
    return str(int(major)*100+int(minor.ljust(2,"0")))


def form_value(key,value):
    if key not in AMOUNTS:
        return value
    return value[8:] if value.startswith("invalid:") else rupees(value)


def fields(kind):
    return [k for k in h.FIELDS[kind] if k!="source"]


def header(kind):
    return [LABELS[k]+(" (INR)" if k in AMOUNTS else "") if k!="status" or kind!="loan" else "Loan status"
            for k in fields(kind)]


def normalize(raw, *, inr):
    rows=[]
    aliases={}
    for item in raw:
        row={k:v.strip() for k,v in item.items() if k!="source"}
        kind=row.get("kind")
        h.check(kind in h.FIELDS,"Select a record type.")
        for k in h.FIELDS[kind]:
            if k!="source":
                row.setdefault(k,"")
        if inr:
            for k in AMOUNTS.intersection(row):
                row[k]=amount(row[k])
        for k in ("original","replaces"):
            if row.get(k):
                row[k]=aliases.get(row[k].upper(),row[k].upper())
        identity={k:v for k,v in row.items() if k not in ("attachment","evidence","remarks")}
        if kind=="loan":
            # Editing receipts must never give the same disbursement a new identity.
            for field in h.LOAN_PAYMENT:
                identity.pop(field,None)
        key=hmac.new(h.auth.OTP_KEY,b"history-source-v1\0"+h.encode(identity),hashlib.sha256)
        row["source"]="TF-"+key.hexdigest()[:40].upper()
        if item.get("source"):
            alias=item["source"].strip().upper()
            h.check(alias not in aliases,"Two rows use the same original reference.")
            aliases[alias]=row["source"]
        rows.append(row)
    return rows


def display(key,value):
    if key in AMOUNTS:
        return money(int(value)) if str(value).isdigit() else "—"
    if key in ("day","entered","end","maturity","start","last"):
        return indian(value)
    if key=="months":
        return ", ".join(indian(m.strip()) for m in value.split(","))
    if key=="method":
        return METHODS.get(value,value)
    return value
