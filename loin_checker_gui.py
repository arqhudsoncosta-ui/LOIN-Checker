"""
loin_checker_gui.py
===================
Interface gráfica do LOIN-Checker.
Selecione o IFC e o XML, clique em Verificar — o relatório abre no navegador.

Para gerar o executável .exe (Windows, sem precisar de Python instalado):
    pip install pyinstaller
    pyinstaller --onefile --windowed --name "LOIN-Checker" loin_checker_gui.py

O .exe gerado estará em dist/LOIN-Checker.exe
"""

import sys
import os
import threading
import webbrowser
import tempfile
import time
from pathlib import Path

# ── Interface gráfica (tkinter — já vem com Python, sem instalar nada) ───────
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# ── Importa o verificador (mesmo arquivo ou embutido) ───────────────────────
try:
    from loin_checker import verificar, exportar_html, exportar_csv
    _CHECKER_OK = True
except ImportError:
    _CHECKER_OK = False


# ── Cores e fontes ────────────────────────────────────────────────────────────
COR_FUNDO      = "#1C2333"
COR_PAINEL     = "#242D42"
COR_CARD       = "#2E3A52"
COR_BORDA      = "#3D4F6E"
COR_AZUL       = "#4A90D9"
COR_AZUL_HOVER = "#5BA3EC"
COR_VERDE      = "#4CAF7D"
COR_VERMELHO   = "#E05C5C"
COR_AMARELO    = "#F0A500"
COR_TEXTO      = "#E8EDF5"
COR_SUBTEXTO   = "#8896B0"
FONTE_TITULO   = ("Segoe UI", 16, "bold")
FONTE_LABEL    = ("Segoe UI", 10)
FONTE_LABEL_B  = ("Segoe UI", 10, "bold")
FONTE_PEQUENA  = ("Segoe UI", 9)
FONTE_MONO     = ("Consolas", 9)


class LOINCheckerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("LOIN-Checker — Verificador de Conformidade BIM")
        self.root.geometry("680x720")
        self.root.minsize(640, 680)
        self.root.configure(bg=COR_FUNDO)
        self.root.resizable(True, True)

        # Tenta centralizar na tela
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        x = (self.root.winfo_screenwidth() // 2) - (w // 2)
        y = (self.root.winfo_screenheight() // 2) - (h // 2)
        self.root.geometry(f"+{x}+{y}")

        self.ifc_path    = tk.StringVar()
        self.xml_path    = tk.StringVar()
        self.status      = tk.StringVar(value="Selecione os arquivos para iniciar a verificação.")
        self.progresso   = tk.DoubleVar(value=0)
        self.resultado_html = None
        self.emitido_por = tk.StringVar()
        self.empresa     = tk.StringVar()
        self.setor       = tk.StringVar()
        self.revisao     = tk.StringVar(value="01")

        self._construir_ui()

    # ── Construção da UI ──────────────────────────────────────────────────────

    def _construir_ui(self):
        # Cabeçalho
        cab = tk.Frame(self.root, bg=COR_PAINEL, pady=16)
        cab.pack(fill="x")

        tk.Label(cab, text="LOIN-Checker",
                 font=("Segoe UI", 20, "bold"),
                 fg=COR_AZUL, bg=COR_PAINEL).pack()
        tk.Label(cab, text="Verificador de Conformidade BIM · ISO/DIS 7817-3:2026",
                 font=FONTE_PEQUENA, fg=COR_SUBTEXTO, bg=COR_PAINEL).pack()

        # Linha decorativa
        tk.Frame(self.root, bg=COR_AZUL, height=2).pack(fill="x")

        # Área principal com scroll
        canvas = tk.Canvas(self.root, bg=COR_FUNDO, highlightthickness=0)
        scrollbar = tk.Scrollbar(self.root, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        main = tk.Frame(canvas, bg=COR_FUNDO, padx=28, pady=20)
        main_window = canvas.create_window((0, 0), window=main, anchor="nw")
        def _on_resize(e):
            canvas.configure(scrollregion=canvas.bbox('all'))
            canvas.itemconfig(main_window, width=canvas.winfo_width())
        main.bind('<Configure>', _on_resize)
        canvas.bind('<Configure>', _on_resize)
        canvas.bind_all('<MouseWheel>', lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), 'units'))

        # ── Card: arquivos ────────────────────────────────────────────────────
        card = tk.Frame(main, bg=COR_CARD,
                        highlightbackground=COR_BORDA, highlightthickness=1)
        card.pack(fill="x", pady=(0, 16))

        tk.Label(card, text="  Arquivos de entrada",
                 font=FONTE_LABEL_B, fg=COR_SUBTEXTO,
                 bg=COR_CARD, anchor="w", pady=8).pack(fill="x")

        tk.Frame(card, bg=COR_BORDA, height=1).pack(fill="x")

        # IFC
        self._linha_arquivo(card,
                            icone="📐",
                            label="Modelo IFC",
                            var=self.ifc_path,
                            tipos=[("Modelo IFC", "*.ifc"), ("Todos", "*.*")],
                            dica="Selecionar modelo IFC...")

        tk.Frame(card, bg=COR_BORDA, height=1).pack(fill="x", padx=16)

        # XML
        self._linha_arquivo(card,
                            icone="📋",
                            label="XML LOIN",
                            var=self.xml_path,
                            tipos=[("XML LOIN", "*.xml"), ("Todos", "*.*")],
                            dica="Selecionar XML LOIN...")

        # ── Card: identificação ──────────────────────────────────────────────────
        card_id = tk.Frame(main, bg=COR_CARD,
                           highlightbackground=COR_BORDA, highlightthickness=1)
        card_id.pack(fill="x", pady=(0, 16))

        tk.Label(card_id, text="  Identificação do relatório",
                 font=FONTE_LABEL_B, fg=COR_SUBTEXTO,
                 bg=COR_CARD, anchor="w", pady=8).pack(fill="x")
        tk.Frame(card_id, bg=COR_BORDA, height=1).pack(fill="x")

        id_grid = tk.Frame(card_id, bg=COR_CARD, padx=16, pady=10)
        id_grid.pack(fill="x")

        campos_id = [
            ("👤  Emitido por",  self.emitido_por, ""),
            ("🏢  Empresa",      self.empresa,     ""),
            ("📂  Setor",        self.setor,       ""),
            ("🔄  Revisão",      self.revisao,     ""),
        ]
        for i, (label, var, placeholder) in enumerate(campos_id):
            row = tk.Frame(id_grid, bg=COR_CARD)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, font=FONTE_LABEL_B, fg=COR_TEXTO,
                     bg=COR_CARD, width=18, anchor="w").pack(side="left")
            e = tk.Entry(row, textvariable=var, font=FONTE_MONO,
                         fg=COR_TEXTO, bg="#1C2536",
                         insertbackground=COR_TEXTO, relief="flat", bd=4,
                         highlightbackground=COR_BORDA, highlightthickness=1)
            e.pack(side="left", fill="x", expand=True)
            if not var.get():
                e.insert(0, placeholder)
                e.config(fg=COR_SUBTEXTO)
                e.bind("<FocusIn>",  lambda ev, v=var, en=e, p=placeholder: self._limpar_hint(ev,v,en,p))
                e.bind("<FocusOut>", lambda ev, v=var, en=e, p=placeholder: self._repor_hint(ev,v,en,p))

        # ── Card: opções de saída ─────────────────────────────────────────────
        card2 = tk.Frame(main, bg=COR_CARD,
                         highlightbackground=COR_BORDA, highlightthickness=1)
        card2.pack(fill="x", pady=(0, 16))

        tk.Label(card2, text="  Exportar relatório",
                 font=FONTE_LABEL_B, fg=COR_SUBTEXTO,
                 bg=COR_CARD, anchor="w", pady=8).pack(fill="x")
        tk.Frame(card2, bg=COR_BORDA, height=1).pack(fill="x")

        ops = tk.Frame(card2, bg=COR_CARD, padx=16, pady=12)
        ops.pack(fill="x")

        self.var_html = tk.BooleanVar(value=True)
        self.var_csv  = tk.BooleanVar(value=True)
        self.var_abrir = tk.BooleanVar(value=True)

        self._checkbox(ops, "Relatório HTML  (abre no navegador)", self.var_html)
        self._checkbox(ops, "Planilha CSV  (abre no Excel)", self.var_csv)
        self._checkbox(ops, "Abrir relatório automaticamente após verificação", self.var_abrir)

        # ── Barra de progresso ────────────────────────────────────────────────
        prog_frame = tk.Frame(main, bg=COR_FUNDO)
        prog_frame.pack(fill="x", pady=(0, 8))

        self.barra = ttk.Progressbar(prog_frame, variable=self.progresso,
                                     maximum=100, mode="indeterminate",
                                     style="Custom.Horizontal.TProgressbar")
        self.barra.pack(fill="x")

        style = ttk.Style()
        style.theme_use("default")
        style.configure("Custom.Horizontal.TProgressbar",
                         troughcolor=COR_CARD,
                         background=COR_AZUL,
                         bordercolor=COR_BORDA,
                         lightcolor=COR_AZUL,
                         darkcolor=COR_AZUL)

        # ── Status ────────────────────────────────────────────────────────────
        self.lbl_status = tk.Label(main, textvariable=self.status,
                                   font=FONTE_PEQUENA, fg=COR_SUBTEXTO,
                                   bg=COR_FUNDO, anchor="w", wraplength=600)
        self.lbl_status.pack(fill="x", pady=(0, 12))

        # ── Botões ────────────────────────────────────────────────────────────
        btns = tk.Frame(main, bg=COR_FUNDO)
        btns.pack(fill="x")

        self.btn_verificar = self._botao(btns, "▶  Verificar", self._iniciar_verificacao,
                                          bg=COR_AZUL, hover=COR_AZUL_HOVER)
        self.btn_verificar.pack(side="left", padx=(0, 8))

        self.btn_abrir = self._botao(btns, "🌐  Abrir relatório", self._abrir_relatorio,
                                      bg=COR_CARD, hover=COR_BORDA)
        self.btn_abrir.pack(side="left", padx=(0, 8))
        self.btn_abrir.config(state="disabled")

        self._botao(btns, "✕  Limpar", self._limpar,
                    bg=COR_CARD, hover=COR_BORDA).pack(side="right")

    def _linha_arquivo(self, pai, icone, label, var, tipos, dica):
        frame = tk.Frame(pai, bg=COR_CARD, padx=16, pady=10)
        frame.pack(fill="x")

        tk.Label(frame, text=f"{icone}  {label}",
                 font=FONTE_LABEL_B, fg=COR_TEXTO,
                 bg=COR_CARD, width=14, anchor="w").pack(side="left")

        entrada = tk.Entry(frame, textvariable=var,
                           font=FONTE_MONO, fg=COR_TEXTO,
                           bg="#1C2536", insertbackground=COR_TEXTO,
                           relief="flat", bd=4,
                           highlightbackground=COR_BORDA,
                           highlightthickness=1)
        entrada.pack(side="left", fill="x", expand=True, padx=(8, 8))
        entrada.insert(0, dica)
        entrada.config(fg=COR_SUBTEXTO)
        entrada.bind("<FocusIn>",  lambda e, v=var, en=entrada, d=dica: self._limpar_dica(e, v, en, d))
        entrada.bind("<FocusOut>", lambda e, v=var, en=entrada, d=dica: self._repor_dica(e, v, en, d))

        btn = tk.Button(frame, text="Procurar…",
                        font=FONTE_PEQUENA, fg=COR_TEXTO,
                        bg=COR_BORDA, activebackground=COR_AZUL,
                        activeforeground="white", relief="flat",
                        padx=10, pady=4, cursor="hand2",
                        command=lambda: self._selecionar(var, tipos, entrada, dica))
        btn.pack(side="left")

    def _limpar_hint(self, event, var, entrada, hint):
        if entrada.get() == hint:
            entrada.delete(0, "end")
            entrada.config(fg=COR_TEXTO)

    def _repor_hint(self, event, var, entrada, hint):
        if not entrada.get():
            entrada.insert(0, hint)
            entrada.config(fg=COR_SUBTEXTO)

    def _limpar_dica(self, event, var, entrada, dica):
        if entrada.get() == dica:
            entrada.delete(0, "end")
            entrada.config(fg=COR_TEXTO)

    def _repor_dica(self, event, var, entrada, dica):
        if not entrada.get():
            entrada.insert(0, dica)
            entrada.config(fg=COR_SUBTEXTO)
            var.set("")

    def _selecionar(self, var, tipos, entrada, dica):
        path = filedialog.askopenfilename(filetypes=tipos)
        if path:
            var.set(path)
            entrada.config(fg=COR_TEXTO)
            entrada.delete(0, "end")
            entrada.insert(0, path)

    def _checkbox(self, pai, texto, var):
        tk.Checkbutton(pai, text=texto, variable=var,
                       font=FONTE_PEQUENA, fg=COR_TEXTO,
                       bg=COR_CARD, activebackground=COR_CARD,
                       activeforeground=COR_TEXTO,
                       selectcolor=COR_AZUL,
                       relief="flat", anchor="w").pack(anchor="w", pady=2)

    def _botao(self, pai, texto, cmd, bg, hover):
        btn = tk.Button(pai, text=texto, command=cmd,
                        font=FONTE_LABEL_B, fg=COR_TEXTO,
                        bg=bg, activebackground=hover,
                        activeforeground=COR_TEXTO,
                        relief="flat", padx=18, pady=8,
                        cursor="hand2", bd=0)
        btn.bind("<Enter>", lambda e: btn.config(bg=hover))
        btn.bind("<Leave>", lambda e: btn.config(bg=bg))
        return btn

    # ── Lógica de verificação ─────────────────────────────────────────────────

    def _iniciar_verificacao(self):
        ifc = self.ifc_path.get().strip()
        xml = self.xml_path.get().strip()

        if not ifc or not Path(ifc).exists():
            messagebox.showerror("Arquivo não encontrado",
                                 "Selecione um arquivo IFC válido.")
            return
        if not xml or not Path(xml).exists():
            messagebox.showerror("Arquivo não encontrado",
                                 "Selecione um arquivo XML LOIN válido.")
            return
        if not _CHECKER_OK:
            messagebox.showerror("Dependência ausente",
                                 "loin_checker.py não encontrado na mesma pasta.\n"
                                 "Coloque loin_checker.py e loin_checker_gui.py juntos.")
            return

        self.btn_verificar.config(state="disabled", text="⏳  Verificando...")
        self.btn_abrir.config(state="disabled")
        self.barra.config(mode="indeterminate")
        self.barra.start(12)
        self._set_status("Carregando modelo IFC — aguarde...", COR_SUBTEXTO)

        threading.Thread(target=self._executar, args=(ifc, xml), daemon=True).start()

    def _executar(self, ifc, xml):
        try:
            self._set_status("Verificando conformidade LOIN...", COR_SUBTEXTO)
            relatorio = verificar(ifc, xml)
            relatorio.emitido_por = self.emitido_por.get().strip()
            relatorio.empresa     = self.empresa.get().strip()
            relatorio.setor       = self.setor.get().strip()
            relatorio.revisao     = self.revisao.get().strip()

            # Pasta de saída = mesma pasta do IFC
            pasta_saida = Path(ifc).parent
            nome_base   = Path(ifc).stem + "_LOIN"

            html_path = None
            csv_path  = None

            if self.var_html.get():
                html_path = str(pasta_saida / f"{nome_base}.html")
                exportar_html(relatorio, html_path)

            if self.var_csv.get():
                csv_path = str(pasta_saida / f"{nome_base}.csv")
                exportar_csv(relatorio, csv_path)

            self.resultado_html = html_path
            self.root.after(0, lambda: self._concluir(relatorio, html_path, csv_path))

        except Exception as ex:
            self.root.after(0, lambda: self._erro(str(ex)))

    def _concluir(self, relatorio, html_path, csv_path):
        self.barra.stop()
        self.barra.config(mode="determinate")
        self.progresso.set(100)
        self.btn_verificar.config(state="normal", text="▶  Verificar")

        pct = relatorio.percentual_conformidade
        cor = COR_VERDE if pct >= 80 else (COR_AMARELO if pct >= 50 else COR_VERMELHO)

        msg = (f"✔  Concluído em {relatorio.duracao_s}s  ·  "
               f"{relatorio.total_elementos} elementos  ·  "
               f"{relatorio.total_checks} verificações  ·  "
               f"{pct}% de conformidade")
        self._set_status(msg, cor)

        if html_path:
            self.btn_abrir.config(state="normal")
            if self.var_abrir.get():
                self._abrir_relatorio()

        arquivos = []
        if html_path: arquivos.append(f"HTML: {html_path}")
        if csv_path:  arquivos.append(f"CSV:  {csv_path}")

        if relatorio.total_falhas == 0:
            titulo = "✔ Modelo em conformidade!"
            detalhe = f"Todos os {relatorio.total_checks} requisitos LOIN estão satisfeitos."
        else:
            titulo = f"⚠ {relatorio.total_falhas} falhas encontradas"
            detalhe = (f"{relatorio.total_ok} OK · {relatorio.total_falhas} falhas\n"
                       f"Conformidade: {pct}%")

        if arquivos:
            detalhe += "\n\nArquivos gerados:\n" + "\n".join(arquivos)

        messagebox.showinfo(titulo, detalhe)

    def _erro(self, msg):
        self.barra.stop()
        self.progresso.set(0)
        self.btn_verificar.config(state="normal", text="▶  Verificar")
        self._set_status(f"Erro: {msg}", COR_VERMELHO)
        messagebox.showerror("Erro na verificação", msg)

    def _abrir_relatorio(self):
        if self.resultado_html and Path(self.resultado_html).exists():
            webbrowser.open(f"file:///{self.resultado_html}")
        else:
            messagebox.showwarning("Relatório não disponível",
                                   "Gere o relatório HTML primeiro.")

    def _limpar(self):
        self.ifc_path.set("")
        self.xml_path.set("")
        self.resultado_html = None
        self.progresso.set(0)
        self.btn_abrir.config(state="disabled")
        self._set_status("Selecione os arquivos para iniciar a verificação.", COR_SUBTEXTO)

    def _set_status(self, msg, cor):
        self.status.set(msg)
        self.lbl_status.config(fg=cor)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()

    # Ícone (ignora se não encontrar)
    try:
        root.iconbitmap("loin_checker.ico")
    except Exception:
        pass

    app = LOINCheckerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
