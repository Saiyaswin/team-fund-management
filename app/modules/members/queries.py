"""Private support threads. Scope both reads and locked mutations to the current workspace."""
from typing import Literal

from fastapi import Depends, Request
from pydantic import Field, field_validator
from sqlalchemy import select, func, or_

from app.modules.identity import service as auth
from app.modules.identity.inputs import Input
from app.modules.identity.models import User, AdminSlot
from app.modules.identity.security import Denied, now
from app.modules.identity.web import actor, db_for, payload
from app.modules.finance.ledger import notify
from app.modules.operations.history_display import indian
from .query_models import Conversation, Message, Seen

CATEGORIES = ("Payment","Loan","Account","Other")
STATES = ("Open","Replied","Resolved")


class Action(Input):
    operation: Literal["new","reply","resolve","reopen","read"]
    thread: int = Field(default=0, ge=0, lt=2**63)
    latest: int = Field(default=0, ge=0, lt=2**63)
    subject: str = Field(default="",max_length=120)
    message: str = Field(default="",max_length=1500)
    category: Literal["Payment","Loan","Account","Other"] | None = None

    @field_validator("subject","message")
    @classmethod
    def clean(cls,value):
        if any(not c.isprintable() and c not in "\r\n\t" for c in value):
            raise ValueError("Invalid character")
        return value.strip()


def scope(db,user,staff):
    slot=auth.slot_for(db,user.id)
    if (staff and not slot) or (not staff and db.info["primary_session"] and db.info["workspace"]!="member"):
        raise Denied()
    return Conversation.member!=user.id if staff else Conversation.member==user.id


def inbox(db,user,staff,params):
    allowed=scope(db,user,staff)
    unread=select(Message.id).where(Message.thread==Conversation.id,Message.sender!=user.id,
        Message.id>func.coalesce(Seen.latest,0)).correlate(Conversation,Seen).exists()
    base=select(Conversation,User.first,User.last,unread.label("unread")).join(
        User,User.id==Conversation.member).outerjoin(Seen,(Seen.thread==Conversation.id)&
        (Seen.reader==user.id)).where(allowed)
    count=db.scalar(select(func.count()).select_from(base.where(unread).subquery()))
    search=params.get("q","").strip()
    category=params.get("category","")
    status=params.get("status","")
    if category:
        base=base.where(Conversation.category==category)
    if status:
        base=base.where(Conversation.status==status)
    if search:
        base=base.where(or_(Conversation.subject.contains(search,autoescape=True),
            (User.first+" "+User.last).contains(search,autoescape=True),
            Conversation.member==int(search) if search.isascii() and search.isdigit() and len(search)<19 else False))
    current=None
    messages=[]
    if "thread" in params:
        key=params["thread"]
        if not key.isascii() or not key.isdigit() or len(key)>19 or int(key)>=2**63:
            raise Denied(404)
        current=db.scalar(select(Conversation).where(allowed,Conversation.id==int(key)))
        if not current:
            raise Denied(404)
        messages=db.execute(select(Message,User.first,User.last).join(User,User.id==Message.sender)
            .where(Message.thread==current.id).order_by(Message.id)).all()
    return dict(threads=db.execute(base.order_by(Conversation.updated_at.desc())).all(),
                current_thread=current,thread_messages=messages,unread_count=count,
                categories=CATEGORIES,states=STATES,staff_inbox=staff,stamp=indian)


def change(db,user,staff,data):
    allowed=scope(db,user,staff)
    action=data.operation
    stamp=now()
    if action=="new":
        if staff or data.thread:
            raise Denied()
        if not data.subject or not data.category:
            raise Denied(422,"Enter a category and subject.")
        thread=Conversation(member=user.id,subject=data.subject,category=data.category,
                            status="Open",updated_at=stamp)
        db.add(thread)
        db.flush()
    else:
        thread=db.scalar(select(Conversation).where(allowed,Conversation.id==data.thread).with_for_update())
        if not thread:
            raise Denied(404)
        last=db.scalar(select(Message.id).where(Message.thread==thread.id)
                       .order_by(Message.id.desc()).limit(1).with_for_update())
        if last!=data.latest:
            raise Denied(409,"The conversation changed. Reload to see the latest message.")
        seen=db.scalar(select(Seen).where(Seen.thread==thread.id,Seen.reader==user.id).with_for_update())
        if seen:
            seen.latest=last
        else:
            db.add(Seen(thread=thread.id,reader=user.id,latest=last))
        if action=="read":
            return thread.id
    if action in ("resolve","reopen"):
        if not staff:
            raise Denied()
        if (action=="reopen")!=(thread.status=="Resolved"):
            raise Denied(409)
        thread.status="Resolved" if action=="resolve" else "Open"
        body="Conversation "+("resolved." if action=="resolve" else "reopened.")
    else:
        if thread.status=="Resolved":
            raise Denied(409,"This conversation is resolved.")
        if not data.message:
            raise Denied(422,"Enter a message.")
        body=data.message
        thread.status="Replied" if staff else "Open"
    thread.updated_at=stamp
    message=Message(thread=thread.id,sender=user.id,body=body,created_at=stamp)
    db.add(message)
    db.flush()
    recipients=[thread.member] if staff else db.scalars(select(AdminSlot.user_id).join(
        User,User.id==AdminSlot.user_id).where(User.state=="ACTIVE",User.id!=user.id))
    for uid in recipients:
        notify(db,uid,f"query:{message.id}", "Update in Help & Queries." if staff else "New message in Member Queries.")
    return thread.id


def install(api):
    async def parse(request:Request):
        return await payload(request,Action)

    @api.post("/{box}/conversation")
    def save(request:Request,box:Literal["help","queries"],data=Depends(parse)):
        with db_for(request) as db:
            user=actor(request,db)
            request.app.state.security.limit("support",str(user.id),count=30,seconds=60)
            key=change(db,user,box=="queries",data)
        return {"next":f"/{box}?thread={key}#conversation"}
