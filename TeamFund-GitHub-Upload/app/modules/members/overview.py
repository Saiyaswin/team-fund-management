"""Member-facing statistics. Never pass the underlying allocations to the browser."""
import calendar
import json
import secrets
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import select, text
from app.modules.audit.models import AuditEvent, Setting
from app.modules.identity.models import User
from app.modules.identity.security import Denied, now
from app.modules.contributions import service as fund
from app.modules.finance.models import Journal, Split
from app.modules.operations import history
from . import service as people


def mysql(db):
    return db.get_bind().dialect.name=="mysql"


def credentials(db,uid):
    owner,sid=db.info.get("history_session",(None,None))
    if owner!=uid or not sid:
        raise Denied()
    return {"uid":uid,"sid":sid}


def stored(db,key,default):
    setting=db.scalar(select(Setting).where(Setting.name==key))
    return setting.value if setting else default


def save(db,user,key,value):
    history.primary(db,user)
    if mysql(db):
        proc="overview_name" if key=="team.name" else "overview_publish"
        payload=value if key=="team.name" else json.dumps(value,separators=(",",":"))
        result=db.execute(text(f"CALL {proc}(:uid,:sid,:payload)"),
                          dict(credentials(db,user.id),payload=payload))
        if result.rowcount!=1:
            raise Denied()
    else:
        setting=db.scalar(select(Setting).where(Setting.name==key))
        if not setting:
            setting=Setting(name=key)
            db.add(setting)
        setting.value=value
        setting.updated_at=now()
        setting.updated_by=user.id
    db.flush()


def read(db,user):
    if mysql(db):
        row=db.execute(text("CALL overview_read(:uid,:sid)"),credentials(db,user.id)).first()
        if not row:
            raise Denied()
        return row[0],json.loads(row[1]) if row[1] else {}
    return stored(db,"team.name","TeamFund"),stored(db,"team.history",{}).get("months",{})


def rename(db,user,name):
    history.primary(db,user)
    name=name.strip()
    if not 1<=len(name)<=80 or not name.isprintable() or not any(ch.isalnum() for ch in name):
        raise Denied(422,"Choose a team name of 1–80 characters with a letter or number.")
    previous,_=read(db,user)
    if previous==name:
        return
    save(db,user,"team.name",name)
    db.add(AuditEvent(action="team.rename",actor=user.id,entity="team",entity_id=1,
                      request_key=secrets.token_hex(16),occurred_at=now(),
                      changes={"previous":previous,"updated":name}))


def empty():
    return dict(due=0,paid=0,eligible=0,full=0)


def add(stats,item):
    stats["due"]+=item["due"]
    stats["paid"]+=item["paid"]
    stats["eligible"]+=1
    stats["full"]+=int(item["paid"]==item["due"])


def publish(db,user):
    # Executed inside the history confirmation transaction. Include the entire
    # historical calendar so a period remains accurate across a month boundary.
    rows=history.active(history.records(db,user,True))
    months=defaultdict(empty)
    joins={}
    payments=defaultdict(list)
    leaders=defaultdict(list)
    for r in rows:
        uid=r["member"]
        if r["kind"]=="membership":
            joins[uid]=min(joins.get(uid,r["day"]),r["day"])
        if r["kind"]=="contribution":
            for key in history.split(r):
                payments[uid,key].append(r["day"])
    for uid in joins:
        for key,item in history.register(rows,uid,through=history.LIVE).items():
            add(months[key],item)
            dates=payments[uid,key]
            if item["paid"]==item["due"] and dates and all(d[:7]==key for d in dates):
                leaders[key].append((max(dates),uid))
    save(db,user,"team.history",dict(months=months,joined=list(joins.items()),
         leaders=[[uid,key] for key,results in leaders.items() for _,uid in sorted(results)]))


def visible_names(db,viewer,ids):
    denied=select(people.Rule.id).where(people.Rule.owner==User.id,
        people.Rule.field.in_(("contact","status")),people.hidden(viewer)).exists()
    return dict(db.execute(select(User.id,User.first+" "+User.last).where(
        people.ACTIVE_ONLY,User.id.in_(ids),~denied)).all())


def joining_dates(db,viewer):
    if mysql(db):
        if "history_session" not in db.info:
            return {}
        return dict(db.execute(text("CALL overview_dates(:uid,:sid)"),credentials(db,viewer)).all())
    joined=stored(db,"team.history",{}).get("joined",[])
    names=visible_names(db,viewer,[uid for uid,_ in joined])
    allowed=set(db.scalars(select(people.Rule.owner).where(people.Rule.field=="joined",~people.hidden(viewer))))
    return {uid:date.fromisoformat(day) for uid,day in joined
            if uid==viewer or (uid in names and uid in allowed)}


def rank(completions):
    # A date-only record makes the relative order of that day's payments unknown.
    days=defaultdict(list)
    for uid,(day,instant) in completions.items():
        days[day].append((instant,uid))
    ordered=[]
    for day in sorted(days):
        entries=days[day]
        key=(lambda x:x[1]) if any(t is None for t,_ in entries) else (lambda x:x)
        ordered.extend(uid for _,uid in sorted(entries,key=key))
    return ordered


def live_completions(db,key,today):
    rows=db.execute(select(fund.Obligation.id,fund.Obligation.member,fund.Obligation.due)
        .join(fund.Cycle).where(fund.Cycle.month==key)).all()
    if not rows:
        return {}
    ids=[row.id for row in rows]
    payments=defaultdict(list)
    for part in db.scalars(select(fund.Settlement).where(fund.Settlement.obligation_id.in_(ids))):
        local=part.paid_at.astimezone(fund.IST)
        payments[part.obligation_id].append((part.amount,local.date(),local,"advance" in part.method.lower()))
    receipts={}
    for part,j in db.execute(select(Split,Journal).join(Journal,Split.journal==Journal.id)
                             .where(Split.obligation_id.in_(ids))):
        original=j.parent if j.kind=="refund" else j.id
        item=receipts.setdefault((part.obligation_id,original),[0,None,False])
        item[0]+=part.amount
        if j.kind!="refund":
            item[1]=j.business_date
            item[2]=j.kind=="advance allocation" or j.kind!="collection"
    for (oid,_),(amount,day,advance) in receipts.items():
        if amount:
            payments[oid].append((amount,day,None,advance))
    result={}
    for oid,uid,due in rows:
        parts=payments[oid]
        if sum(x[0] for x in parts)!=due or any(a<=0 or adv or not d or not key<=d<=today for a,d,t,adv in parts):
            continue
        last=max(d for _,d,_,_ in parts)
        times=[t for _,d,t,_ in parts if d==last]
        result[uid]=(last,max(times) if all(times) else None)
    return result


def champions(db,user,today):
    key=today.replace(day=1)
    if key<history.LIVE:
        if mysql(db):
            return [f"{first} {last}" for first,last in db.execute(
                text("CALL overview_champions(:uid,:sid)"),credentials(db,user.id))]
        ordered=[uid for uid,m in stored(db,"team.history",{}).get("leaders",[]) if m==key.isoformat()[:7]]
    else:
        ordered=rank(live_completions(db,key,today))
    names=visible_names(db,user.id,ordered)
    return [names[uid] for uid in ordered if uid in names][:2]


def stats(values):
    due=sum(x["due"] for x in values)
    paid=sum(x["paid"] for x in values)
    pct=(Decimal(paid)*100/due).quantize(Decimal("0.1"),rounding=ROUND_HALF_UP) if due else Decimal(0)
    return dict(due=due,paid=paid,pending=due-paid,percent=str(pct),unpaid=str(100-pct))


def dashboard(db,user,today,query,team_data=None):
    name,past=team_data if team_data is not None else read(db,user)
    years=list(range(today.year,history.START.year-1,-1))
    def year(field):
        value=query.get(field,"")
        return int(value) if value in map(str,years) else today.year
    my,ay,by=map(year,("progress_year","annual_year","performance_year"))
    chosen=query.get("progress_month","")
    month=int(chosen) if chosen in map(str,range(1,13)) else today.month
    month=max(9 if my==2025 else 1,min(month,today.month if my==today.year else 12))
    totals={}
    for y in {my,ay,by}:
        data=[empty() for _ in range(12)]
        for m in range(1,13):
            key=date(y,m,1)
            if history.START<=key<history.LIVE and key<=today:
                data[m-1]=past.get(key.isoformat()[:7],empty())
        for r in fund.history(db,None,y):
            if history.LIVE<=r["month"]<=today:
                add(data[r["month"].month-1],r)
        totals[y]=data
    return dict(team=name,today=today,years=years,names=list(calendar.month_name)[1:],
                month=month,month_year=my,annual_year=ay,performance_year=by,
                monthly=stats([totals[my][month-1]]),annual=stats(totals[ay]),bars=totals[by],
                champions=champions(db,user,today))
