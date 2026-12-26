"""Interactive setup only. No key arguments, shell input or plaintext files."""
import json
import os
from pathlib import Path
import secrets
import tkinter as tk
from tkinter import messagebox, simpledialog

from app.core.config import local_workstation
from app.modules.identity.inputs import Email
from tools.local_backup import protect


def location():
    if not local_workstation():
        raise RuntimeError("Local workstation required")
    return Path(os.environ["LOCALAPPDATA"])/"TeamFund"/"brevo.dpapi"


def otp_key():
    path=location().with_name("otp-key.dpapi")
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        with path.open("xb") as f:
            f.write(protect(secrets.token_bytes(32)))
    value=protect(path.read_bytes(),decrypt=True)
    if len(value)!=32:
        raise RuntimeError("Invalid protected key")
    return value


def credentials():
    values=json.loads(protect(location().read_bytes(),decrypt=True))
    return values["sender"],values["api_key"]


def save(sender,key):
    target=location()
    target.parent.mkdir(parents=True,exist_ok=True)
    encrypted=protect(json.dumps(dict(sender=sender,api_key=key)).encode())
    pending=target.with_name(secrets.token_hex(16)+".pending")
    with pending.open("xb") as stream:
        stream.write(encrypted)
    pending.replace(target)


def main():
    root=tk.Tk()
    root.withdraw()
    root.attributes("-topmost",True)
    title="TeamFund | Brevo"
    try:
        while True:
            address=simpledialog.askstring(title,"Enter the verified Brevo sender email for TeamFund.",parent=root)
            if address is None:
                return "cancelled"
            try:
                sender=Email(email=address).email
            except ValueError:
                messagebox.showwarning(title,"Check the sender address.",parent=root)
                continue
            key=simpledialog.askstring(title,"Brevo transactional API key (not SMTP credentials).\n"
                                       "Save with Windows DPAPI for TeamFund only.",show="*",parent=root)
            if key is None:
                return "cancelled"
            key=key.strip()
            if not (20<=len(key)<=1024 and key.isascii() and key.isprintable() and " " not in key):
                messagebox.showwarning(title,"Check the API key format.",parent=root)
                continue
            save(sender,key)
            if credentials()!=(sender,key):
                raise RuntimeError()
            return "Protected Brevo profile saved and read back"
    finally:
        root.destroy()


if __name__=="__main__":
    try:
        print(main())
    except Exception:
        raise SystemExit("Private setup unavailable.") from None
