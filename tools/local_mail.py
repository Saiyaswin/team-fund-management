"""Display unexpired local mail only on the operator desktop, never stdout."""
import tkinter as tk
from app.modules.identity.mail import read_local


def main():
    win = tk.Tk()
    win.title("TeamFund · Private local inbox")
    tk.Label(win, text="Newest first. Use only your latest code. Close after use.", pady=15).pack()
    body = tk.Frame(win)
    body.pack()

    def refresh():
        for row in body.winfo_children():
            row.destroy()
        for i, msg in enumerate(read_local()):
            tk.Label(body, text=msg["purpose"] + " · " + msg["email"], padx=12).grid(row=i, column=0)
            field = tk.Entry(body, width=48, show="*")
            field.insert(0, msg["code"])
            field.configure(state="readonly")
            field.grid(row=i, column=1, pady=8)
            tk.Button(body, text="Reveal", command=lambda e=field: e.config(show="")).grid(row=i, column=2)
    tk.Button(win, text="Refresh inbox", command=refresh).pack(pady=12)
    refresh()
    win.mainloop()


if __name__ == "__main__":
    main()
