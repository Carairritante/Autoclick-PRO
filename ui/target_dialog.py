"""ui/target_dialog.py — Dialogos pra criar/editar/escolher Alvos (Targets).

3 dialogos:
  - TargetCaptureDialog: esconde app, espera 3s, captura janela ativa
  - TargetEditDialog:    edita campos do target (nome, kind, exe/URL, hints)
  - TargetPickerDialog:  lista targets salvos e devolve o id escolhido
                          (usado no step_dialog branch open_target)
"""
from __future__ import annotations

import os
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.targets import (Target, TargetManager, TARGETS_PATH,
                            get_browser_url_from_hwnd,
                            get_foreground_window_info)


# Heuristica simples: nomes de processo de browsers conhecidos
_BROWSER_PROCS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
                  "opera.exe", "vivaldi.exe"}


class TargetCaptureDialog(tk.Toplevel):
    """Modal de captura: esconde, espera 3s, le info da janela ativa.

    Apos captura, mostra preview + permite editar antes de salvar.
    result: Target | None
    """

    def __init__(self, parent: tk.Tk, T: dict, mgr: TargetManager) -> None:
        super().__init__(parent)
        self._T = T
        self._mgr = mgr
        self.result: Target | None = None

        self.title("Capturar Alvo")
        self.configure(bg=T["bg"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.attributes("-topmost", True)

        self._build_capture_step()

        self.update_idletasks()
        try:
            px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
            py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(0, px)}+{max(0, py)}")
        except Exception:
            pass

    def _build_capture_step(self) -> None:
        T = self._T
        for w in self.winfo_children():
            w.destroy()

        tk.Label(self, text="🎯  Capturar Alvo", bg=T["bg"], fg=T["text"],
                 font=("Segoe UI", 14, "bold")
                 ).pack(padx=24, pady=(16, 4))
        tk.Label(self,
                 text="Vou esconder esta janela e capturar o que estiver em foco em 3s.\n"
                      "Abra o app/janela/aba que voce quer salvar como alvo agora.",
                 bg=T["bg"], fg=T["subtext"], font=("Segoe UI", 10),
                 justify="center"
                 ).pack(padx=24, pady=(0, 12))

        btn_row = tk.Frame(self, bg=T["bg"])
        btn_row.pack(pady=(4, 16))
        tk.Button(btn_row, text="📸 Capturar em 3s", command=self._do_capture,
                  bg=T["accent"], fg="white", activebackground=T["accent_h"],
                  font=("Segoe UI", 11, "bold"), relief="flat",
                  padx=18, pady=8, cursor="hand2"
                  ).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text="Cancelar", command=self._cancel,
                  bg=T["card"], fg=T["text"], activebackground=T["card_h"],
                  font=("Segoe UI", 10), relief="flat",
                  padx=14, pady=8, cursor="hand2"
                  ).pack(side="left")
        self.bind("<Escape>", lambda e: self._cancel())

    def _do_capture(self) -> None:
        """Esconde, espera 3s, captura. Roda em thread pra UI nao travar."""
        self.withdraw()

        def _work():
            time.sleep(3.0)
            info = get_foreground_window_info()
            self.after(0, lambda: self._on_capture_done(info))

        threading.Thread(target=_work, daemon=True).start()

    def _on_capture_done(self, info: dict) -> None:
        if not info:
            self.deiconify()
            messagebox.showerror("Captura falhou",
                                  "Nao consegui detectar a janela em foco. Tente de novo.",
                                  parent=self)
            return
        # Heuristica: se for browser, tenta capturar URL
        proc = (info.get("process_name") or "").lower()
        url = ""
        if proc in _BROWSER_PROCS:
            url = get_browser_url_from_hwnd(info.get("hwnd", 0))
        # Constroi Target sugerido
        title = info.get("title", "")
        if url:
            kind = "browser_url"
            name = self._suggest_name_for_url(url, title)
        elif proc:
            kind = "app"
            name = title or proc
        else:
            kind = "window_title"
            name = title or "Janela sem titulo"
        exe = info.get("exe_path", "") if kind == "app" else ""
        if proc == "applicationframehost.exe":
            exe = ""   # apps da Microsoft Store: este processo só desenha a janela
        target = Target(
            name=name,
            kind=kind,
            url=url,
            title_pattern=title if kind == "window_title" else "",
            title_hint=self._extract_title_hint(title),
            process_hint=proc,
            exe_path=exe,
        )
        self.deiconify()
        self._build_review_step(target)

    @staticmethod
    def _suggest_name_for_url(url: str, title: str) -> str:
        """Sugere nome amigavel pra um Target browser_url."""
        # Prefere o titulo da pagina se nao for vazio/generico
        if title and len(title) > 3 and not title.lower().startswith("http"):
            # Remove sufixo "- Google Chrome" etc
            for suf in (" - Google Chrome", " - Microsoft Edge",
                        " — Mozilla Firefox", " - Brave"):
                if title.endswith(suf):
                    title = title[: -len(suf)]
                    break
            return title.strip() or url
        return url

    @staticmethod
    def _extract_title_hint(title: str) -> str:
        """Extrai parte estavel do titulo pra usar como hint de "ja aberto"."""
        if not title:
            return ""
        # Pega ate o primeiro " - " ou os primeiros 30 chars
        if " - " in title:
            return title.split(" - ")[0].strip()[:50]
        return title[:50]

    def _build_review_step(self, target: Target) -> None:
        T = self._T
        for w in self.winfo_children():
            w.destroy()
        self.title("Revisar Alvo Capturado")

        tk.Label(self, text="🎯  Revisar e Salvar", bg=T["bg"], fg=T["text"],
                 font=("Segoe UI", 14, "bold")
                 ).pack(padx=24, pady=(16, 4))

        info_text = self._format_target_preview(target)
        tk.Label(self, text=info_text, bg=T["bg"], fg=T["subtext"],
                 font=("Consolas", 9), justify="left"
                 ).pack(padx=24, pady=(0, 10))

        # Edita nome
        frm = tk.Frame(self, bg=T["bg"]); frm.pack(padx=24, pady=4, fill="x")
        tk.Label(frm, text="Nome amigavel:", bg=T["bg"], fg=T["text"],
                 font=("Segoe UI", 10)).pack(anchor="w")
        self._name_var = tk.StringVar(value=target.name)
        tk.Entry(frm, textvariable=self._name_var, width=42,
                 bg=T["card"], fg=T["text"], insertbackground=T["text"],
                 font=("Consolas", 10), relief="flat", bd=4
                 ).pack(fill="x", pady=2)

        # Pra apps, deixa editar exe_path
        if target.kind == "app":
            tk.Label(frm, text="Executável (abre o app se ele estiver fechado):",
                     bg=T["bg"], fg=T["subtext"], font=("Segoe UI", 9)
                     ).pack(anchor="w", pady=(8, 0))
            self._exe_var = tk.StringVar(value=target.exe_path)
            erow = tk.Frame(frm, bg=T["bg"]); erow.pack(fill="x", pady=2)
            tk.Entry(erow, textvariable=self._exe_var,
                     bg=T["card"], fg=T["text"], insertbackground=T["text"],
                     font=("Consolas", 10), relief="flat", bd=4
                     ).pack(side="left", fill="x", expand=True)
            tk.Button(erow, text="📂", command=self._pick_exe,
                      bg=T["card"], fg=T["text"], relief="flat",
                      cursor="hand2", padx=8
                      ).pack(side="left", padx=(4, 0))
        else:
            self._exe_var = None

        self._target = target

        # Botoes
        btn_row = tk.Frame(self, bg=T["bg"])
        btn_row.pack(pady=16)
        tk.Button(btn_row, text="💾 Salvar Alvo", command=self._save,
                  bg=T["green"], fg="white", activebackground=T["green_h"],
                  font=("Segoe UI", 10, "bold"), relief="flat",
                  padx=14, pady=6, cursor="hand2"
                  ).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text="🔄 Capturar de novo", command=self._build_capture_step,
                  bg=T["card"], fg=T["text"], activebackground=T["card_h"],
                  font=("Segoe UI", 10), relief="flat",
                  padx=12, pady=6, cursor="hand2"
                  ).pack(side="left", padx=4)
        tk.Button(btn_row, text="Cancelar", command=self._cancel,
                  bg=T["card"], fg=T["text"], activebackground=T["card_h"],
                  font=("Segoe UI", 10), relief="flat",
                  padx=12, pady=6, cursor="hand2"
                  ).pack(side="left", padx=4)
        self.bind("<Escape>", lambda e: self._cancel())
        self.bind("<Return>", lambda e: self._save())

    @staticmethod
    def _format_target_preview(target: Target) -> str:
        lines = [f"Tipo:      {target.kind}"]
        if target.url:
            lines.append(f"URL:       {target.url[:70]}")
        if target.process_hint:
            lines.append(f"Processo:  {target.process_hint}")
        if target.title_hint:
            lines.append(f"Titulo:    {target.title_hint}")
        if target.title_pattern:
            lines.append(f"Padrao:    {target.title_pattern[:70]}")
        return "\n".join(lines)

    def _pick_exe(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Selecionar executavel",
            filetypes=[("Executaveis", "*.exe"), ("Todos", "*.*")],
        )
        if path and self._exe_var:
            self._exe_var.set(path)

    def _save(self) -> None:
        target = self._target
        target.name = self._name_var.get().strip() or "Sem nome"
        if self._exe_var:
            target.exe_path = self._exe_var.get().strip()
        self.result = target
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


class TargetPickerDialog(tk.Toplevel):
    """Modal pra escolher um Target salvo. Devolve o id.

    Mostra lista com nome + tipo + preview. Botoes: Selecionar, Criar Novo, Cancelar.
    Criar Novo abre TargetCaptureDialog, salva no manager, e ja seleciona.
    """

    def __init__(self, parent: tk.Tk, T: dict, mgr: TargetManager,
                  current_id: str = "") -> None:
        super().__init__(parent)
        self._T = T
        self._mgr = mgr
        self.result: str | None = None

        self.title("Escolher Alvo")
        self.configure(bg=T["bg"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self._build()
        self._populate()
        # Seleciona o atual se houver
        if current_id:
            for i, t in enumerate(self._targets_snapshot):
                if t.id == current_id:
                    self._tree.selection_set(self._tree.get_children()[i])
                    break

        self.update_idletasks()
        try:
            px = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
            py = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(0, px)}+{max(0, py)}")
        except Exception:
            pass

    def _build(self) -> None:
        T = self._T
        tk.Label(self, text="🎯  Escolher Alvo", bg=T["bg"], fg=T["text"],
                 font=("Segoe UI", 12, "bold")
                 ).pack(padx=20, pady=(14, 4))
        tk.Label(self, text="Alvos salvos — selecione um pra o macro abrir/focar.",
                 bg=T["bg"], fg=T["subtext"], font=("Segoe UI", 9)
                 ).pack(padx=20, pady=(0, 8))

        frm = tk.Frame(self, bg=T["bg"])
        frm.pack(padx=14, pady=6)
        self._tree = ttk.Treeview(
            frm, columns=("name", "kind", "preview"),
            show="headings", height=10, selectmode="browse",
            style="Seq.Treeview",
        )
        self._tree.heading("name",    text="Nome")
        self._tree.heading("kind",    text="Tipo")
        self._tree.heading("preview", text="Preview")
        self._tree.column("name", width=160, anchor="w")
        self._tree.column("kind", width=90, anchor="center")
        self._tree.column("preview", width=300, anchor="w")
        self._tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(frm, orient="vertical", command=self._tree.yview)
        sb.pack(side="right", fill="y")
        self._tree.configure(yscrollcommand=sb.set)

        btn_row = tk.Frame(self, bg=T["bg"])
        btn_row.pack(pady=(8, 14))
        tk.Button(btn_row, text="📸 Capturar Novo", command=self._capture_new,
                  bg=T["accent"], fg="white", activebackground=T["accent_h"],
                  font=("Segoe UI", 10, "bold"), relief="flat",
                  padx=14, pady=6, cursor="hand2"
                  ).pack(side="left", padx=(0, 6))
        tk.Button(btn_row, text="✕ Remover", command=self._delete,
                  bg=T["card"], fg=T["text"], activebackground=T["card_h"],
                  font=("Segoe UI", 10), relief="flat",
                  padx=12, pady=6, cursor="hand2"
                  ).pack(side="left", padx=2)
        tk.Button(btn_row, text="Selecionar", command=self._confirm,
                  bg=T["green"], fg="white", activebackground=T["green_h"],
                  font=("Segoe UI", 10, "bold"), relief="flat",
                  padx=14, pady=6, cursor="hand2"
                  ).pack(side="left", padx=6)
        tk.Button(btn_row, text="Cancelar", command=self._cancel,
                  bg=T["card"], fg=T["text"], activebackground=T["card_h"],
                  font=("Segoe UI", 10), relief="flat",
                  padx=12, pady=6, cursor="hand2"
                  ).pack(side="left")

        self._tree.bind("<Double-1>", lambda e: self._confirm())
        self.bind("<Return>", lambda e: self._confirm())
        self.bind("<Escape>", lambda e: self._cancel())

    def _populate(self) -> None:
        for it in self._tree.get_children():
            self._tree.delete(it)
        self._targets_snapshot = self._mgr.get_all()
        for t in self._targets_snapshot:
            preview = t.url or t.exe_path or t.title_pattern or t.title_hint or ""
            preview = preview[:70]
            self._tree.insert("", "end", values=(t.name, t.kind, preview))
        # Se nao tem nenhum, mostra hint
        if not self._targets_snapshot:
            self._tree.insert("", "end", values=("(nenhum alvo salvo)", "", "Clique 'Capturar Novo' pra criar"))

    def _capture_new(self) -> None:
        dlg = TargetCaptureDialog(self, self._T, self._mgr)
        self.wait_window(dlg)
        if dlg.result:
            self._mgr.add(dlg.result)
            try:
                self._mgr.save(TARGETS_PATH)
            except OSError as exc:
                messagebox.showerror("Erro ao salvar",
                                      f"Nao foi possivel salvar alvos:\n{exc}",
                                      parent=self)
            self._populate()
            # Seleciona o recem-criado (ultima linha)
            children = self._tree.get_children()
            if children:
                self._tree.selection_set(children[-1])
                self._tree.see(children[-1])

    def _delete(self) -> None:
        sel = self._tree.selection()
        if not sel or not self._targets_snapshot:
            return
        idx = self._tree.index(sel[0])
        if idx >= len(self._targets_snapshot):
            return
        target = self._targets_snapshot[idx]
        if not messagebox.askyesno("Remover Alvo",
                                     f"Remover '{target.name}'?\n\n"
                                     "Steps que usam esse alvo vao falhar silenciosamente.",
                                     parent=self):
            return
        self._mgr.remove(target.id)
        try:
            self._mgr.save(TARGETS_PATH)
        except OSError:
            pass
        self._populate()

    def _confirm(self) -> None:
        sel = self._tree.selection()
        if not sel or not self._targets_snapshot:
            return
        idx = self._tree.index(sel[0])
        if idx >= len(self._targets_snapshot):
            return
        self.result = self._targets_snapshot[idx].id
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()
