"""pbdCorpus - interface gráfica (Tkinter + PostgreSQL).

Requisitos:  pip install psycopg2-binary
Uso:         coloque este arquivo na mesma pasta de schema.sql, seed.sql e
             queries.sql e execute:  python app.py
"""
import os
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import psycopg2
from psycopg2 import sql

BASE = os.path.dirname(os.path.abspath(__file__))
TABELAS = ["entrevistador", "bolsista", "entrevista", "entrevistado",
           "etapa", "edita", "anota"]
VIEWS = ["vw_entrevistados", "vw_etapa_individual", "vw_etapa_dupla"]


def caminho_sql(nome):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        return p
    return filedialog.askopenfilename(title=f"Localize {nome}",
                                      filetypes=[("SQL", "*.sql")]) or None


def carregar_consultas(caminho):
    """Divide queries.sql em (título, sql) usando os comentários '--'."""
    if not caminho:
        return []
    with open(caminho, encoding="utf-8") as f:
        texto = f.read()
    consultas = []
    for bloco in texto.split(";"):
        linhas = bloco.strip().splitlines()
        titulo = " ".join(l.strip().lstrip("-").strip() for l in linhas
                          if l.strip().startswith("--"))
        corpo = "\n".join(l for l in linhas
                          if not l.strip().startswith("--")).strip()
        if corpo:
            consultas.append((titulo or corpo[:60], corpo))
    return consultas


class DB:
    def __init__(self):
        self.conn = None

    def connect(self, **kw):
        # mensagens do servidor em ASCII: evita UnicodeDecodeError no Windows (pt-BR)
        kw.setdefault("options", "-c lc_messages=C")
        self.conn = psycopg2.connect(**kw)

    def run(self, query, params=None):
        try:
            with self.conn.cursor() as cur:
                cur.execute(query, params)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchall() if cur.description else []
            self.conn.commit()
            return cols, rows
        except Exception:
            self.conn.rollback()
            raise

    def colunas(self, tabela):
        _, rows = self.run(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=%s "
            "ORDER BY ordinal_position", (tabela,))
        return rows

    def pk(self, tabela):
        _, rows = self.run(
            "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
            "ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey) "
            "WHERE i.indrelid=%s::regclass AND i.indisprimary", (tabela,))
        return [r[0] for r in rows]


class Form(tk.Toplevel):
    """Diálogo modal. campos = [(nome, valor, tipo, bloqueado)]; tipo: txt|bool|senha."""

    def __init__(self, master, titulo, campos):
        super().__init__(master)
        self.title(titulo)
        self.resultado = None
        self.vars = {}
        for i, (nome, valor, tipo, fixo) in enumerate(campos):
            ttk.Label(self, text=nome).grid(row=i, column=0, sticky="e", padx=8, pady=3)
            if tipo == "bool":
                var = tk.BooleanVar(value=bool(valor))
                w = ttk.Checkbutton(self, variable=var)
            else:
                var = tk.StringVar(value="" if valor is None else str(valor))
                w = ttk.Entry(self, textvariable=var, width=38,
                              show="*" if tipo == "senha" else "")
            if fixo:
                w.state(["disabled"])
            w.grid(row=i, column=1, padx=8, pady=3, sticky="w")
            self.vars[nome] = (var, tipo)
        bt = ttk.Frame(self)
        bt.grid(row=len(campos), column=0, columnspan=2, pady=8)
        ttk.Button(bt, text="OK", command=self.ok).pack(side="left", padx=4)
        ttk.Button(bt, text="Cancelar", command=self.destroy).pack(side="left", padx=4)
        self.bind("<Return>", lambda e: self.ok())
        self.grab_set()
        self.wait_window()

    def ok(self):
        self.resultado = {
            n: (v.get() if t == "bool" else (v.get().strip() or None))
            for n, (v, t) in self.vars.items()}
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("pbdCorpus")
        self.geometry("1150x620")
        self.db = DB()
        self.conectado = self.conectar()
        if not self.conectado:
            self.destroy()
            return
        self.cols, self.rows = [], []
        self.consultas = carregar_consultas(caminho_sql("queries.sql"))
        self.montar()

    # ---------- conexão ----------
    def conectar(self):
        while True:
            r = Form(self, "Conectar ao PostgreSQL", [
                ("host", "localhost", "txt", False),
                ("port", "5432", "txt", False),
                ("dbname", "pbdcorpus", "txt", False),
                ("user", "postgres", "txt", False),
                ("password", None, "senha", False)]).resultado
            if not r:
                return False
            try:
                self.db.connect(**{k: v for k, v in r.items() if v})
                return True
            except UnicodeDecodeError:
                messagebox.showerror(
                    "Erro de conexão",
                    "Não foi possível conectar. Verifique:\n"
                    "- a senha do usuário postgres;\n"
                    "- se o banco informado já foi criado;\n"
                    "- se o serviço do PostgreSQL está ativo.")
            except Exception as e:
                messagebox.showerror("Erro de conexão", str(e))

    # ---------- interface ----------
    def montar(self):
        menu = tk.Menu(self)
        m = tk.Menu(menu, tearoff=0)
        m.add_command(label="Recriar esquema (schema.sql)",
                      command=lambda: self.rodar_script("schema.sql"))
        m.add_command(label="Popular dados (seed.sql)",
                      command=lambda: self.rodar_script("seed.sql"))
        m.add_separator()
        m.add_command(label="Sair", command=self.destroy)
        menu.add_cascade(label="Banco", menu=m)
        self.config(menu=menu)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.aba_dados(nb)
        self.aba_consultas(nb)

    def criar_tree(self, pai):
        fr = ttk.Frame(pai)
        fr.pack(fill="both", expand=True, pady=4)
        tv = ttk.Treeview(fr, show="headings")
        sy = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        sx = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sy.pack(side="right", fill="y")
        sx.pack(side="bottom", fill="x")
        tv.pack(fill="both", expand=True)
        return tv

    def preencher(self, tv, cols, rows):
        tv.delete(*tv.get_children())
        tv["columns"] = cols
        for c in cols:
            tv.heading(c, text=c)
            tv.column(c, width=max(90, len(c) * 11), anchor="w")
        for i, r in enumerate(rows):
            tv.insert("", "end", iid=str(i),
                      values=["" if v is None else v for v in r])

    def erro(self, e):
        diag = getattr(e, "diag", None)
        msg = getattr(diag, "message_primary", None) or str(e)
        messagebox.showerror("Erro", msg)

    # ---------- aba Dados (CRUD) ----------
    def aba_dados(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="Dados")
        topo = ttk.Frame(f)
        topo.pack(fill="x", padx=6, pady=6)
        self.cb = ttk.Combobox(topo, values=TABELAS + VIEWS, state="readonly", width=24)
        self.cb.set(TABELAS[0])
        self.cb.pack(side="left")
        self.cb.bind("<<ComboboxSelected>>", lambda e: self.carregar())
        for txt, cmd in [("Inserir", self.inserir), ("Editar", self.editar),
                         ("Excluir", self.excluir), ("Atualizar", self.carregar)]:
            ttk.Button(topo, text=txt, command=cmd).pack(side="left", padx=3)
        self.tv_dados = self.criar_tree(f)
        self.carregar()

    def carregar(self):
        try:
            self.cols, self.rows = self.db.run(
                sql.SQL("SELECT * FROM {} ORDER BY 1").format(sql.Identifier(self.cb.get())))
        except Exception as e:
            return self.erro(e)
        self.preencher(self.tv_dados, self.cols, self.rows)

    def executar_cmd(self, q, params):
        try:
            self.db.run(q, params)
        except Exception as e:
            return self.erro(e)
        self.carregar()

    def somente_leitura(self):
        if self.cb.get() in VIEWS:
            messagebox.showinfo("Somente leitura", "Views não podem ser alteradas.")
            return True
        return False

    def linha_selecionada(self):
        s = self.tv_dados.selection()
        if not s:
            messagebox.showinfo("Seleção", "Selecione uma linha primeiro.")
            return None
        return self.rows[int(s[0])]

    def inserir(self):
        if self.somente_leitura():
            return
        t = self.cb.get()
        campos = [(n, None, "bool" if dt == "boolean" else "txt", False)
                  for n, dt in self.db.colunas(t)]
        r = Form(self, f"Inserir em {t}", campos).resultado
        if not r:
            return
        q = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(t),
            sql.SQL(", ").join(map(sql.Identifier, r)),
            sql.SQL(", ").join([sql.Placeholder()] * len(r)))
        self.executar_cmd(q, list(r.values()))

    def editar(self):
        if self.somente_leitura():
            return
        linha = self.linha_selecionada()
        if not linha:
            return
        t = self.cb.get()
        meta, pk = self.db.colunas(t), self.db.pk(t)
        nomes = [n for n, _ in meta]
        if all(n in pk for n in nomes):
            messagebox.showinfo("Editar", "Esta tabela só tem chaves: exclua e insira de novo.")
            return
        campos = [(n, v, "bool" if dt == "boolean" else "txt", n in pk)
                  for (n, dt), v in zip(meta, linha)]
        r = Form(self, f"Editar {t}", campos).resultado
        if not r:
            return
        sets = [n for n in r if n not in pk]
        atual = dict(zip(nomes, linha))
        q = sql.SQL("UPDATE {} SET {} WHERE {}").format(
            sql.Identifier(t),
            sql.SQL(", ").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in sets),
            sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in pk))
        self.executar_cmd(q, [r[n] for n in sets] + [atual[n] for n in pk])

    def excluir(self):
        if self.somente_leitura():
            return
        linha = self.linha_selecionada()
        if not linha or not messagebox.askyesno("Excluir", "Excluir o registro selecionado?"):
            return
        t = self.cb.get()
        pk = self.db.pk(t)
        atual = dict(zip(self.cols, linha))
        q = sql.SQL("DELETE FROM {} WHERE {}").format(
            sql.Identifier(t),
            sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in pk))
        self.executar_cmd(q, [atual[n] for n in pk])

    # ---------- aba Consultas ----------
    def aba_consultas(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="Consultas")
        esq = ttk.Frame(f)
        esq.pack(side="left", fill="y", padx=6, pady=6)
        self.lb = tk.Listbox(esq, width=55, exportselection=False)
        for i, (titulo, _) in enumerate(self.consultas, 1):
            self.lb.insert("end", f"{i}. {titulo}")
        self.lb.pack(fill="y", expand=True)
        self.lb.bind("<<ListboxSelect>>", self.escolher)
        dire = ttk.Frame(f)
        dire.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.txt = tk.Text(dire, height=9, font=("Consolas", 10))
        self.txt.pack(fill="x")
        self.txt.bind("<Control-Return>", lambda e: self.executar())
        ttk.Button(dire, text="Executar (Ctrl+Enter)",
                   command=self.executar).pack(anchor="w", pady=4)
        self.tv_cons = self.criar_tree(dire)

    def escolher(self, _):
        s = self.lb.curselection()
        if s:
            self.txt.delete("1.0", "end")
            self.txt.insert("1.0", self.consultas[s[0]][1])
            self.executar()

    def executar(self):
        try:
            cols, rows = self.db.run(self.txt.get("1.0", "end").strip())
        except Exception as e:
            return self.erro(e)
        self.preencher(self.tv_cons, cols, rows)
        if not cols:
            messagebox.showinfo("OK", "Comando executado.")
        self.carregar()
        return "break"

    # ---------- scripts ----------
    def rodar_script(self, nome):
        p = caminho_sql(nome)
        if not p or not messagebox.askyesno(
                "Confirmar", f"Executar {nome}? Dados existentes podem ser apagados."):
            return
        try:
            with open(p, encoding="utf-8") as f:
                self.db.run(f.read())
        except Exception as e:
            return self.erro(e)
        self.carregar()
        messagebox.showinfo("Pronto", f"{nome} executado com sucesso.")


if __name__ == "__main__":
    app = App()
    if app.conectado:
        app.mainloop()
