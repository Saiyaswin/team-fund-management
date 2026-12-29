"""Historical evidence stays distinct from active identities and verified transactions."""
import hashlib
import json
import re
from datetime import date
from sqlalchemy import select
from cryptography.fernet import Fernet
from app.modules.identity.security import now, Denied
from app.modules.finance.ledger import today
from app.modules.finance.models import Journal
from .documents import read_book
from .models import Batch, Imported

HEADER=["Kind","Member ref","Record ref","Date YYYY-MM-DD","Paise","Method","Loan ref","Member name"]
TEST_CIPHER=Fernet(Fernet.generate_key())


def seal(db,data,decode=False):
    cipher=getattr(db.get_bind(),"archive_cipher",None)
    if cipher:
        return (cipher.decrypt if decode else cipher.encrypt)(data)
    if db.get_bind().dialect.name=="sqlite":
        return (TEST_CIPHER.decrypt if decode else TEST_CIPHER.encrypt)(data)
    from tools.local_backup import protect
    return protect(data,decrypt=decode)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def row_keys(row):
    return digest(json.dumps(row[:2]+row[3:],ensure_ascii=False).casefold().encode()),digest(row[2].encode())


def validate(db,rows):
    seen=set()
    for index,row in enumerate(rows,2):
        kind,member,ref,day,amount,method,loan,name=row
        try:
            if any(not re.fullmatch("[A-Z0-9-]{1,64}",x) for x in (member,ref)):
                raise ValueError
            if date.fromisoformat(day)>today() or len(day)!=10:
                raise ValueError
            if kind=="MEMBER":
                if not name or not name[0].isalpha() or amount or method or loan or ref!=member:
                    raise ValueError
            else:
                if kind not in ("CONTRIBUTION","LOAN","INTEREST","REPAYMENT") or name:
                    raise ValueError
                if not re.fullmatch("[1-9][0-9]{0,14}",amount):
                    raise ValueError
                if kind in ("INTEREST","REPAYMENT"):
                    if not re.fullmatch("[A-Z0-9-]{1,64}",loan):
                        raise ValueError
                elif loan:
                    raise ValueError
                if method not in (("",) if kind=="INTEREST" else ("CASH","UPI","BANK_TRANSFER","GATEWAY")):
                    raise ValueError
        except ValueError:
            raise Denied(422,f"Row {index}: invalid identifiers, date, method or amount.") from None
        fingerprint,key=row_keys(row)
        conflict=select(Imported.id).where((Imported.fingerprint==fingerprint)|(Imported.business_key==key))
        if (fingerprint in seen or key in seen or db.scalar(conflict) or
                db.scalar(select(Journal.id).where(Journal.evidence.in_([p+":"+ref for p in ("BANK","CASH","CLEARING")])))):
            raise Denied(409,f"Row {index}: duplicate or existing record.")
        seen.update((fingerprint,key))
    members={r[1] for r in rows if r[0]=="MEMBER"}
    loans={r[2]:r for r in rows if r[0]=="LOAN"}
    for index,r in enumerate(rows,2):
        if r[1] not in members or (r[6] and (r[6] not in loans or loans[r[6]][1]!=r[1] or loans[r[6]][3]>r[3])):
            raise Denied(422,f"Row {index}: include the matching member and original loan in this file.")


def stage(db,user,raw):
    checksum=digest(raw)
    if db.scalar(select(Batch.id).where(Batch.digest==checksum)):
        raise Denied(409,"File already staged. Review the original batch.")
    try:
        rows=read_book(raw)
    except Exception:
        raise Denied(422,"Use the single-sheet TeamFund XLSX template without formulas or links.") from None
    if len(rows)<2 or rows.pop(0)!=HEADER:
        raise Denied(422,"Use the unchanged header and at least one data row.")
    validate(db,rows)
    protected=seal(db,json.dumps(rows,ensure_ascii=False).encode())
    if len(protected)>60000:
        raise Denied(413,"Reduce the workbook size.")
    batch=Batch(digest=checksum,submitted_by=user.id,created_at=now(),encrypted=protected,row_count=len(rows))
    db.add(batch)
    db.flush()
    return batch


def read(db,batch):
    return json.loads(seal(db,batch.encrypted,True))


def confirm(db,user,uid,checksum):
    batch=db.scalar(select(Batch).where(Batch.id==uid).with_for_update())
    if not batch or batch.confirmed_at or batch.submitted_by!=user.id or batch.digest!=checksum:
        raise Denied(409,"Preview changed or already confirmed.")
    rows=read(db,batch)
    if not isinstance(rows,list):
        raise Denied()
    validate(db,rows)
    for number,row in enumerate(rows,2):
        fingerprint,key=row_keys(row)
        db.add(Imported(batch=uid,row_no=number,fingerprint=fingerprint,business_key=key))
    batch.confirmed_at,batch.confirmed_by=now(),user.id
    db.flush()
