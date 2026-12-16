"""decode(): fórmula exportada do SE -> texto que o compilador do SE aceita de volta.

Os textos de exemplo seguem o export real (txformula com códigos $NNNNNN e marcadores de campo), com nomes
inventados. Rodar: python -m unittest discover -s tests
"""
import unittest

from sesuite_mcp import rules

MARK = "8a7c00e240f03d4c0140f482c1d55bd2_"
ENT, COL_SIM, COL_NAO, COL_GRUPO = (MARK + str(i) for i in (1, 2, 3, 4))
OLD_ITEM, CUR_ITEM, GRUPO_1, BOTAO = (MARK + str(i) for i in (10, 11, 12, 13))


def radio(oid, column, label=None, value="0"):
    return {"oid": oid, "fgtype": "6", "oidattributemodel": f"model-{column}", "nmlabel": label, "nmvalue": value}


def form_doc():
    """Formulário mínimo: rbsim e rbnao com uma opção cada, rbgrupo com três opções."""
    cols = ("rbsim", "rbnao", "rbgrupo")
    return {"form": {
        "AttListData": {f"a{i}": {"oid": f"attr-{c}", "oidattrmodel": f"model-{c}", "idname": c, "oidentity": "ent"}
                        for i, c in enumerate(cols)},
        "entityList": {"ent": {"idname": "chamado"}},
        "itemList": {
            "22222w1w22": radio("22222w1w22", "rbsim", "Sim"),
            "22222w1w33": radio("22222w1w33", "rbnao", "Não"),
            **{f"g{i}": radio(f"g{i}", "rbgrupo", f"Opção {i}", str(i)) for i in (1, 2, 3)},
            "btn1": {"oid": "btn1", "fgtype": "23", "idstruct": "BtnBuscar"},
        },
        "exportFormula": {
            "markEntityList": {"ent": ENT},
            "markAttribList": {"model-rbsim": COL_SIM, "model-rbnao": COL_NAO, "model-rbgrupo": COL_GRUPO},
            "markStructList": {"11111w1w11": OLD_ITEM, "22222w1w22": CUR_ITEM, "g1": GRUPO_1, "btn1": BOTAO},
            "structList": {
                "11111w1w11": {"oid": "11111w1w11", "idstruct": None, "fgtype": "6", "nmvalue": "0", "idname": "rbsim"},
                "22222w1w22": {"oid": "22222w1w22", "idstruct": None, "fgtype": "6", "nmvalue": "0", "idname": "rbsim"},
                "g1": {"oid": "g1", "idstruct": None, "fgtype": "6", "nmvalue": "1", "idname": "rbgrupo"},
                "btn1": {"oid": "btn1", "idstruct": "BtnBuscar", "fgtype": "23", "nmvalue": None, "idname": None},
            },
        },
    }}


class GridActions(unittest.TestCase):
    """Caso 1: HABILITARACAOGRID/DESABILITARACAOGRID gravados com 1 a 3; o compilador quer os nomes."""

    def test_numeros_viram_nomes(self):
        text = "x = $301453('GridItens';'1,2,3')\r\nx = $301452('GridItens';'1,3')\r\nRETORNO VERDADEIRO"
        self.assertEqual(rules.decode(text), "x = HABILITARACAOGRID('GridItens';'Incluir,Alterar,Excluir')\n"
                                             "x = DESABILITARACAOGRID('GridItens';'Incluir,Excluir')\n"
                                             "RETORNO VERDADEIRO")

    def test_uma_acao_e_indentacao(self):
        text = "SE(a = 1)\r\n          x = $301453('GridItens';'2')\r\nSENAO\r\n     x = 0\r\nFIM"
        self.assertIn("          x = HABILITARACAOGRID('GridItens';'Alterar')", rules.decode(text))

    def test_numero_desconhecido_fica(self):
        self.assertEqual(rules.decode("x = $301452('G';'2,9')"), "x = DESABILITARACAOGRID('G';'Alterar,9')")

    def test_nome_ja_escrito_nao_muda(self):
        text = "x = HABILITARACAOGRID('G';'Incluir,Excluir')"
        self.assertEqual(rules.decode(text), text)


class ExecuteScript(unittest.TestCase):
    """Caso 2: EXECUTESCRIPT('Botao';'4') -> 'Clique'; os outros números de evento não foram conferidos e ficam."""

    def test_clique(self):
        self.assertEqual(rules.decode("x = $212344('BtnAtualizar';'4')"), "x = EXECUTESCRIPT('BtnAtualizar';'Clique')")

    def test_maiuscula_e_varias_linhas(self):
        text = "X = $212344('BtnA';'4')\r\n     x = $212344('BtnB';'4')"
        self.assertEqual(rules.decode(text), "X = EXECUTESCRIPT('BtnA';'Clique')\n     x = EXECUTESCRIPT('BtnB';'Clique')")

    def test_outro_evento_fica_numero(self):
        self.assertEqual(rules.decode("x = $212344('BtnAtualizar';'5')"), "x = EXECUTESCRIPT('BtnAtualizar';'5')")

    def test_nome_ja_escrito_nao_muda(self):
        self.assertEqual(rules.decode("x = EXECUTESCRIPT('BtnAtualizar';'Clique')"), "x = EXECUTESCRIPT('BtnAtualizar';'Clique')")


class RadioOptionItem(unittest.TestCase):
    """Caso 3: coluna gravada com o item da opção ("<marca da coluna>:<marca do item>"). O compilador recusa
    'coluna:coluna'; fica só a coluna, com um comentário na linha de cima."""

    def decode_lines(self, text):
        return rules.decode(text, form_doc()).split("\n")

    def test_item_de_outra_revisao(self):
        lines = self.decode_lines(f"SE(a = 1)\r\n          x = $208268('';'';'';'';'';'';'';'';'{COL_SIM}:{OLD_ITEM}';resp)"
                                  "\r\nSENAO\r\n     x = 0\r\nFIM")
        self.assertEqual(len(lines), 6)
        note, code = lines[1:3]
        self.assertEqual(code, "          x = ACAO('';'';'';'';'';'';'';'';'rbsim';resp)")
        self.assertTrue(note.startswith("          // sesuite-mcp: "), note)
        self.assertIn("11111w1w11", note)
        self.assertIn("de outra revisão", note)
        # o comentário não cita a coluna: quem procura a coluna nas regras acha a instrução, não o aviso
        self.assertNotIn("rbsim", note)

    def test_item_desta_revisao_mostra_o_rotulo(self):
        note, code = self.decode_lines(f"x = $208268('';'';'';'';'';'';'{COL_SIM}:{CUR_ITEM}';'';'')")
        self.assertIn("opção 'Sim' desta revisão", note)
        self.assertEqual(code, "x = ACAO('';'';'';'';'';'';'rbsim';'';'')")

    def test_varios_pares_na_mesma_linha_um_comentario(self):
        lines = self.decode_lines(f"x = $208268('';'';'';'';'';'';'{COL_SIM}:{OLD_ITEM},{COL_SIM}:{CUR_ITEM}';'';'')")
        self.assertEqual(len(lines), 2)
        self.assertIn("11111w1w11", lines[0])
        self.assertIn("22222w1w22", lines[0])
        self.assertEqual(lines[1], "x = ACAO('';'';'';'';'';'';'rbsim,rbsim';'';'')")

    def test_coluna_com_varias_opcoes_pede_conferencia(self):
        note, code = self.decode_lines(f"x = $208268('';'';'';'';'';'';'{COL_GRUPO}:{GRUPO_1}';'';'')")
        self.assertIn("3 opções", note)
        self.assertIn("rbgrupo", code)

    def test_nao_sobra_coluna_dois_pontos(self):
        text = rules.decode(f"x = $208268('{COL_SIM}:{OLD_ITEM}';'';'';'';'';'';'';'';'')\r\nRETORNO VERDADEIRO", form_doc())
        self.assertNotIn("rbsim:rbsim", text)
        self.assertNotRegex(text, r"[0-9a-f]{32}_\d+")

    def test_par_que_nao_e_opcao_nao_mexe(self):
        text = rules.decode(f"x = $208268('';'';'';'';'';'';'{COL_SIM}:{BOTAO}';'';'')", form_doc())
        self.assertNotIn("sesuite-mcp", text)
        self.assertIn("'rbsim:BtnBuscar'", text)

    def test_sem_formulario_nao_mexe(self):
        text = f"x = $208268('';'';'';'';'';'';'{COL_SIM}:{OLD_ITEM}';'';'')"
        self.assertEqual(rules.decode(text), text.replace("$208268", "ACAO"))

    def test_campo_comum_sem_aviso(self):
        text = rules.decode(f"c1 = $208037('{ENT}';'{COL_NAO}')", form_doc())
        self.assertEqual(text, "c1 = VALORCAMPO('chamado';'rbnao')")


class ExistingBehaviour(unittest.TestCase):
    """O que o decode já fazia continua igual."""

    def test_operacoes_de_secao(self):
        self.assertEqual(rules.decode("x = $210241('secX';'2,4,6';'')"),
                         "x = ACAOGRUPO('secX';'Desabilitar,Não requerido,Ocultar';'')")

    def test_opcao_por_numero(self):
        self.assertEqual(rules.decode("a = ATIVIDADE(1)"), "a = ATIVIDADE('Identificador')")

    def test_codigo_desconhecido_fica(self):
        self.assertEqual(rules.decode("x = $999999('a')"), "x = $999999('a')")

    def test_vazio(self):
        self.assertEqual(rules.decode(None), "")


class ExistingRules(unittest.TestCase):
    def test_regra_gravada_sai_legivel(self):
        doc = form_doc()
        F = doc["form"]
        F["itemList"]["btn1"]["nmlabel"] = "Buscar"
        F["efstructformEventList"] = [{"cdformula": "7", "fgevent": "4", "oidstructform": "btn1"}]
        F["formulaList"] = {"7": {"cdformula": "7", "txformula": (
            f"x = $212344('BtnAtualizar';'4')\r\nx = $301452('Grid';'1,3')\r\n"
            f"x = $208268('';'';'';'';'';'';'';'';'{COL_SIM}:{OLD_ITEM}';resp)\r\nRETORNO VERDADEIRO")}}
        (rule,) = rules.existing_rules(doc)
        self.assertEqual((rule["event"], rule["field"]), ("clique", "Buscar"))
        src = rule["source"].split("\n")
        self.assertEqual(src[0], "x = EXECUTESCRIPT('BtnAtualizar';'Clique')")
        self.assertEqual(src[1], "x = DESABILITARACAOGRID('Grid';'Incluir,Excluir')")
        self.assertTrue(src[2].startswith("// sesuite-mcp: "))
        self.assertEqual(src[3], "x = ACAO('';'';'';'';'';'';'';'';'rbsim';resp)")


if __name__ == "__main__":
    unittest.main()
