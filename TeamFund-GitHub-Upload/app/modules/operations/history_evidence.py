"""Local encrypted evidence. No client filenames, inline rendering or public storage."""
import os
from pathlib import Path
import re
from fastapi import Request, Response

from app.modules.identity.web import check_origin,db_for
from app.modules.identity.security import Denied
from app.modules.finance.upi import png,MAX_BYTES
from . import archive,history as h


def directory(db):
    engine=db.get_bind()
    if engine.dialect.name=="sqlite":
        return engine.history_evidence
    if os.name=="posix" and engine.dialect.name=="mysql" and engine.url.database=="teamfund":
        root=engine.history_evidence
        if (not getattr(engine,"archive_cipher",None) or root.resolve()!=root
                or not root.is_dir() or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077):
            raise Denied()
        return root
    if engine.dialect.name!="mysql" or os.name!="nt" or engine.url.database not in ("teamfund_dev","teamfund_test"):
        raise Denied()
    root=Path(os.environ["LOCALAPPDATA"])/"TeamFund"/"HistoryEvidence"/engine.url.database
    if root.resolve()!=root:
        raise Denied()
    root.mkdir(parents=True,exist_ok=True)
    return root


def check_pdf(data):
    # Conservative subset. Reject hidden objects, actions, forms and external resources.
    clean=data.rstrip()
    if (not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)[\r\n]",clean)
            or not clean.endswith(b"%%EOF") or clean.count(b"%%EOF")!=1
            or not re.search(rb"/Type\s*/Page\b",clean)
            or re.search(rb"/(?:JavaScript|JS|AA|A|OpenAction|Launch|EmbeddedFiles?|Filespec|RichMedia|"
                         rb"SubmitForm|XFA|AcroForm|Encrypt|ObjStm|URI|GoToR|Sound|Movie|ImportData|"
                         rb"FileAttachment|Collection|Annot)\b|/[A-Za-z0-9]*#[0-9a-fA-F]{2}",clean,re.I)):
        raise Denied(422,"Choose a flat PDF without forms, links, scripts or attachments, or upload a photo.")
    pointer=re.search(rb"startxref\s+([0-9]{1,8})\s+%%EOF$",clean)
    if not pointer or not clean[int(pointer[1]):].startswith(b"xref"):
        raise Denied(422,"Choose a standard PDF or save a picture of the receipt.")


def store(db,user,content):
    key=archive.digest(str(user.id).encode()+b":"+content)
    path=directory(db)/key
    try:
        with path.open("xb") as output:
            output.write(archive.seal(db,content))
    except FileExistsError:
        pass
    read(db,user.id,key)
    return key


def read(db,owner,key):
    if not re.fullmatch("[0-9a-f]{64}",key):
        raise Denied()
    path=directory(db)/key
    try:
        if path.is_symlink() or path.stat().st_size>8_000_000:
            raise Denied()
        data=archive.seal(db,path.read_bytes(),True)
    except Exception:
        raise Denied(409,"Evidence unavailable. Attach the file again.") from None
    if archive.digest(str(owner).encode()+b":"+data)!=key:
        raise Denied()
    return data


def install(api,officer):
    @api.post("/records/evidence")
    async def upload(request:Request,width:int=0,height:int=0):
        check_origin(request)
        size=request.headers.get("content-length","")
        if not size.isdigit() or len(size)>7 or not 0<int(size)<=MAX_BYTES:
            raise Denied(413,"Choose a smaller file.")
        with db_for(request) as db:
            user=officer(request,db)
            request.app.state.security.limit("history-upload",str(user.id),30,300)
        data=bytearray()
        async for part in request.stream():
            if len(data)+len(part)>int(size):
                raise Denied(413,"Choose a smaller file.")
            data.extend(part)
        mime=request.headers.get("content-type")
        if mime=="application/pdf":
            if len(data)>4_000_000:
                raise Denied(413,"Select a PDF no larger than 4 MB.")
            check_pdf(bytes(data))
            content=bytes(data)
        elif mime=="application/octet-stream":
            content=png(width,height,bytes(data))
        else:
            raise Denied(415,"Choose a PDF, JPG or PNG.")
        with db_for(request) as db:
            return {"attachment":store(db,officer(request,db),content)}

    @api.get("/records/evidence/{key}")
    def download(request:Request,key:str,batch:int=0):
        with db_for(request) as db:
            user=officer(request,db)
            if batch:
                _,draft=h.review(db,user,batch)
                allowed=any(r.get("attachment")==key for r in draft["history"])
                owner=user.id if allowed else None
            else:
                owner=next((r["actor"] for r in h.records(db,user,True) if r.get("attachment")==key),None)
            if not owner:
                raise Denied()
            content=read(db,owner,key)
            h.auth.audit(db,"history.evidence",user,user.id)
            extension="pdf" if content.startswith(b"%PDF-") else "png"
            return Response(content,media_type="application/octet-stream",headers={
                "Content-Disposition":f'attachment; filename="TeamFund-evidence.{extension}"',
                "X-Content-Type-Options":"nosniff","Cache-Control":"private, no-store"})
