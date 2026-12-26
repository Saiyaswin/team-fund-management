from datetime import date
from typing import Annotated, Literal
from pydantic import Field, field_validator
from app.modules.identity.inputs import Input

Amount=Annotated[int,Field(gt=0,le=2**63-1)]
Part=Annotated[int,Field(ge=0,le=2**63-1)]
Text=Annotated[str,Field(min_length=1,max_length=500,pattern=r"\S")]
Asset=Literal["cash","bank"]


class Ref(Input):
    ref: str = Field(pattern="^[A-Z0-9][A-Z0-9-]{2,63}$")


class Target(Input):
    target: Amount


class Dated(Ref):
    amount: Amount
    day: date


class Item(Input):
    id: Amount
    amount: Amount


class Order(Ref):
    member: Amount | None=None
    method: Literal["UPI","BANK_TRANSFER","CASH","GATEWAY"]
    amount: Amount
    items: list[Item]=Field(min_length=1)


class Verify(Dated):
    link: Amount
    target: Amount | None=None
    destination: str
    checked: Literal["confirmed"]
    gateway: str=""
    note: str=Field(default="",max_length=500)


class Refund(Dated,Target):
    items: list[Item]=Field(min_length=1)
    note: Text


class Statement(Dated):
    side: Literal["credit","debit"]
    destination: str


class Match(Target):
    link: Amount


class Review(Target):
    note: Text


class Reverse(Review,Ref):
    pass


class Undo(Reverse):
    link: Amount


class Settlement(Target,Ref):
    day: date
    fee: Part


class Expense(Dated):
    asset: Asset
    title: Text
    category: Text
    note: Text
    attachment: str=Field(default="",max_length=3500)

    @field_validator("attachment")
    @classmethod
    def safe(cls,value):
        if len(value.encode("utf-8"))>3500 or any(not x.isprintable() and x not in "\r\n\t" for x in value) or "<" in value:
            raise ValueError("Only inert plain text receipts are accepted.")
        return value


class LoanRate(Input):
    percent: str=Field(pattern=r"^(?:[0-9]{1,2}(?:\.[0-9]{1,2})?|100(?:\.0{1,2})?)$")


class Loan(Input):
    accepted_rate_bps: Part | None=None
    accept_rate: Literal["confirmed"] | None=None
    amount: Amount
    days: int=Field(ge=7,le=366)
    purpose: Text
    note: Text


class Vote(Target):
    choice: Literal["approve","reject"]


class DirectApproval(Target):
    reason: Text
    confirmed: Literal["confirmed"]


class Release(Target,Ref):
    asset: Asset


class Transfer(Target,Dated):
    member: Amount
    method: Literal["NEFT","IMPS","RTGS","UPI","Bank transfer"]
    checked: Literal["confirmed"]
    width: int=Field(default=0,ge=0,le=2000)
    height: int=Field(default=0,ge=0,le=2000)
    asset: Literal["bank"]="bank"


class Repay(Dated,Release):
    checked: Literal["confirmed"]


SCHEMAS=dict(loan_rate=LoanRate,order=Order,verify=Verify,refund=Refund,statement=Statement,match=Match,
               investigate=Review,expense=Expense,correct=Review,reverse=Reverse,direct_approve=DirectApproval,
             settle=Settlement,request=Loan,vote=Vote,decide=Vote,
             disburse=Release,repay=Repay,undo_repayment=Undo)
