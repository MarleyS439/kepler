"""Memória pesquisável (memory/recall.py) e quem a usa: agente, filtro de texto, estudo e documento ativo."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.agent import Agent, Reply  # noqa: E402
from core.tool_calls import ToolTextFilter, strip_tool_calls  # noqa: E402
from memory import recall as recall_module  # noqa: E402
from memory.active_context import ActiveDocumentManager  # noqa: E402
from memory.recall import DOC, FACT, HEADER, STUDY, TURN, Recall, chunks, is_correction, strip_notes, terms  # noqa: E402


class TempRecall(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.recall = Recall(self.folder / "memoria.db")

    def tearDown(self):
        self.recall.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class RecallTest(TempRecall):
    def test_finds_an_earlier_answer_and_ignores_unrelated_questions(self):
        self.recall.remember_turn("qual a porta do jellyfin no docker?", "O Jellyfin está na porta 8096 do container.", "c1")
        block, hits = self.recall.context_for("em que porta ficou o jellyfin?")
        self.assertTrue(block.startswith(HEADER))
        self.assertIn("8096", block)
        self.assertEqual([hit.kind for hit in hits], [TURN])
        self.assertEqual(self.recall.context_for("receita de bolo de cenoura")[0], "")
        # Uma palavra comum só não basta para um trecho entrar
        self.assertEqual(self.recall.context_for("qual a porta do ssh?")[0], "")

    def test_what_is_already_in_the_conversation_does_not_repeat(self):
        self.recall.remember_turn("qual a porta do jellyfin no docker?", "O Jellyfin está na porta 8096 do container.", "c1")
        asked = {recall_module.fold("qual a porta do jellyfin no docker?")}
        self.assertEqual(self.recall.context_for("porta do jellyfin", exclude=asked)[0], "")

    def test_facts_need_one_rare_word_and_only_facts_can_be_asked(self):
        self.recall.remember_fact("O usuário usa Arch Linux com KDE Plasma")
        self.recall.index_document("/docs/arch.txt", "Guia de instalação do Arch Linux passo a passo com particionamento. " * 5)
        block, hits = self.recall.context_for("qual distro eu tenho? arch?", only_facts=True)
        self.assertIn("Arch Linux com KDE", block)
        self.assertEqual({hit.kind for hit in hits}, {FACT})

    def test_long_answers_are_cut_and_tags_never_stored(self):
        self.recall.remember_turn("explique o contrato de locação", "Texto " * 500 + "<lembrar>x</lembrar>")
        text = self.recall._connect().execute("SELECT text FROM items").fetchone()[0]
        self.assertLess(len(text), 1300)
        self.assertNotIn("lembrar", text)

    def test_trivial_turns_are_not_kept(self):
        self.assertIsNone(self.recall.remember_turn("oi", "Olá! Como posso ajudar hoje?"))
        self.assertIsNone(self.recall.remember_turn("qual a porta do jellyfin?", "8096"))
        self.assertEqual(self.recall.count(), 0)

    def test_duplicates_are_kept_once(self):
        for _ in range(3):
            self.recall.remember_fact("O usuário prefere respostas curtas")
        self.assertEqual(self.recall.count(FACT), 1)

    def test_correction_drops_the_answer_and_keeps_what_the_user_said(self):
        reply = Reply(text="O Jellyfin está na porta 8080 do container.")
        self.recall.learn("qual a porta do jellyfin no docker?", reply, "c1")
        self.assertIsNone(self.recall.learn_correction("e o plex?"))
        self.assertEqual(self.recall.learn_correction("não, é a 8096"), "qual a porta do jellyfin no docker?")
        block, hits = self.recall.context_for("porta do jellyfin no docker")
        self.assertNotIn("8080", block)
        self.assertIn("não, é a 8096", block)
        self.assertEqual([hit.kind for hit in hits], [FACT])
        # Só corrige uma vez
        self.assertIsNone(self.recall.learn_correction("não, é a 8097"))

    def test_correction_phrases(self):
        for text in ("não, é a 8097", "Errado", "tá errado isso", "na verdade é 9000", "não é isso", "você errou o nome"):
            self.assertTrue(is_correction(text), text)
        for text in ("não sei", "não quero música agora", "nao funciona o wifi", "errei a senha, como recupero?"):
            self.assertFalse(is_correction(text), text)

    def test_bad_rating_forgets_the_answer(self):
        self.recall.remember_turn("qual a capital da Austrália?", "A capital da Austrália é Sydney, a maior cidade.")
        self.assertEqual(self.recall.forget_answer("qual a capital  da Austrália?"), 1)
        self.assertEqual(self.recall.context_for("capital da Austrália")[0], "")

    def test_forget_last_takes_the_notes_made_after_it(self):
        self.recall.remember_fact("O usuário mora em Curitiba")
        self.recall.remember_turn("qual editor eu devia usar?", "Para o seu caso, o Neovim com LSP resolve bem.")
        self.recall.remember_fact("O usuário disse: eu uso o Neovim")
        self.assertTrue(self.recall.forget_last())
        self.assertEqual([text for _, text in self.recall.facts()], ["O usuário mora em Curitiba"])
        self.assertEqual(self.recall.count(TURN), 0)
        self.assertFalse(self.recall.forget_last())

    def test_forget_conversation(self):
        self.recall.remember_turn("qual a porta do jellyfin no docker?", "O Jellyfin está na porta 8096 do container.", "c1")
        self.recall.remember_turn("qual a porta do plex no docker?", "O Plex está na porta 32400 do container.", "c2")
        self.recall.forget_conversation("c1")
        self.assertEqual(self.recall.count(TURN), 1)

    def test_documents_replace_the_previous_reading_and_report_when_cut(self):
        self.recall.index_document("/d/a.txt", "versão antiga do arquivo com prazo de entrega " * 30)
        count, cut = self.recall.index_document("/d/a.txt", "versão nova do arquivo com multa por atraso " * 30)
        self.assertFalse(cut)
        self.assertEqual(self.recall.count(DOC), count)
        self.assertIn("multa", self.recall.context_for("multa por atraso no arquivo")[0])
        self.assertEqual(self.recall.context_for("prazo de entrega antigo")[0], "")
        with patch.object(recall_module, "MAX_DOC_CHUNKS", 2):
            self.assertEqual(self.recall.index_document("/d/b.txt", "palavra " * 2000), (2, True))

    def test_only_the_latest_documents_stay(self):
        with patch.object(recall_module, "MAX_DOCUMENTS", 2):
            for name in ("a", "b", "c"):
                self.recall.index_document(f"/d/{name}.txt", f"conteúdo do arquivo {name} com várias palavras aqui")
        sources = {row[0] for row in self.recall._connect().execute("SELECT DISTINCT source FROM items")}
        self.assertEqual(sources, {"/d/b.txt", "/d/c.txt"})

    def test_facts_have_a_limit(self):
        with patch.object(recall_module, "MAX_FACTS", 3):
            for number in range(5):
                self.recall.remember_fact(f"Fato número {number} sobre o usuário")
        self.assertEqual([text for _, text in self.recall.facts()][0], "Fato número 2 sobre o usuário")

    def test_strange_queries_do_not_break_the_search(self):
        self.recall.remember_fact('O usuário usa "aspas" e OR NEAR( no texto')
        for query in ('"', "OR AND NOT", "NEAR(", "*", "a" * 500, ""):
            self.recall.search(query)

    def test_migrates_the_old_study_base(self):
        old = self.folder / "knowledge.json"
        words = [f"termo{i}" for i in range(900)]
        old.write_text(json.dumps({"sources": ["/estudos"], "chunks": [
            {"file": "/estudos/a.md", "text": " ".join(words[:700])},
            {"file": "/estudos/a.md", "text": " ".join(words[600:900])},
        ]}), encoding="utf-8")
        self.assertGreater(self.recall.migrate_knowledge(old), 0)
        self.assertFalse(old.exists())
        self.assertTrue((self.folder / "knowledge.json.migrado").exists())
        self.assertEqual(self.recall.studied(), ["/estudos"])
        # A sobreposição antiga não duplica o texto
        text = " ".join(row[0] for row in self.recall._connect().execute("SELECT text FROM items ORDER BY id"))
        self.assertIn("termo899", text)


class LearnTest(TempRecall):
    def test_turns_that_used_the_internet_are_not_kept(self):
        self.recall.learn("quem ganhou o jogo de ontem do campeonato?", Reply(text="O time A venceu por 2 a 1 ontem.", tools=["browser"]), "c")
        self.assertEqual(self.recall.count(), 0)

    def test_what_the_user_tells_about_themselves_is_kept_in_their_words(self):
        for said in ("Pra você saber, eu uso o Neovim no dia a dia.", "Eu moro em Curitiba", "Meu notebook é um Dell com 12 GB de RAM.",
                     "Prefiro respostas curtas, tá?"):
            self.assertEqual(self.recall.learn(said, Reply(text="Entendi, vou levar isso em conta."), "c"),
                             [f"O usuário disse: {said.rstrip('.')}"], said)
        for said in ("Qual a capital da Austrália?", "meu wifi caiu agora", "minha internet está lenta", "como eu uso o git?",
                     "abre o firefox pra mim"):
            self.assertEqual(self.recall.learn(said, Reply(text="Aqui está a resposta pedida."), "c"), [], said)

    def test_what_the_model_writes_never_becomes_memory(self):
        # Inventou uma anotação numa pergunta sem relação
        self.assertEqual(self.recall.learn("Qual a capital da Austrália?", Reply(text="Canberra é a capital.",
                                           notes=["Australianos adoram coalas"]), "c"), [])
        # Anotação ligada ao que a pessoa disse: guarda a frase dela, não a do modelo
        self.assertEqual(self.recall.learn("Trabalho com Java e Spring no escritório", Reply(text="Legal, é uma ótima stack.",
                                           notes=["O usuário trabalha com Java desde 2010"]), "c"),
                         ["O usuário disse: Trabalho com Java e Spring no escritório"])

    def test_no_facts_from_turns_with_skills_or_outside_content(self):
        self.assertEqual(self.recall.learn("eu uso o Emacs, confere no arquivo", Reply(text="O arquivo confirma o Emacs.", tools=["document"]), "c"), [])
        self.assertEqual(self.recall.learn("eu uso o Emacs, como está no documento", Reply(text="Isso, o documento diz Emacs.", outside=True), "c"), [])
        self.assertEqual(self.recall.count(FACT), 0)

    def test_instant_answers_and_errors_are_not_kept(self):
        self.recall.learn("aumenta o volume do computador", Reply(text="Volume em 60% agora, pronto.", instant=True), "c")
        self.recall.learn("qual a porta do jellyfin?", Reply(text="O modelo não respondeu a tempo.", error=True), "c")
        self.assertEqual(self.recall.count(), 0)


class HelpersTest(unittest.TestCase):
    def test_terms_stem_and_drop_empty_words(self):
        self.assertEqual(terms("Quais são os contratos de você?"), ["contra"])
        self.assertEqual(terms("servidores"), terms("servidor"))
        self.assertEqual(terms("contrato"), terms("contratos"))

    def test_chunks_overlap(self):
        pieces = chunks(" ".join(f"p{i}" for i in range(400)), 180, 40)
        self.assertEqual(len(pieces), 3)
        self.assertTrue(pieces[1].startswith("p140 "))
        self.assertEqual(chunks("curto demais"), [])

    def test_strip_notes(self):
        self.assertEqual(strip_notes("Feito.<lembrar>a</lembrar> Mais."), "Feito. Mais.")
        self.assertEqual(strip_notes("Feito. <lembrar>cort"), "Feito.")


class NoteFilterTest(unittest.TestCase):
    def run_filter(self, parts):
        text_filter = ToolTextFilter()
        shown = "".join(text_filter.feed(part) for part in parts) + text_filter.flush()
        return shown, text_filter.notes

    def test_notes_are_hidden_even_split_across_fragments(self):
        shown, notes = self.run_filter(["Beleza, anotado. ", "<lem", "brar>O usuário usa", " Arch</lem", "brar>"])
        self.assertEqual(shown.strip(), "Beleza, anotado.")
        self.assertEqual(notes, ["O usuário usa Arch"])

    def test_text_after_a_note_still_shows(self):
        shown, notes = self.run_filter(["Ok.<lembrar>a</lembrar>", " E mais", " isto."])
        self.assertEqual(shown, "Ok. E mais isto.")
        self.assertEqual(notes, ["a"])

    def test_unfinished_note_disappears(self):
        shown, notes = self.run_filter(["Fim. <lembrar>cort"])
        self.assertEqual((shown.strip(), notes), ("Fim.", []))

    def test_a_lone_angle_bracket_is_not_lost(self):
        self.assertEqual(self.run_filter(["se a < b", " então"])[0], "se a < b então")

    def test_notes_without_marks_are_hidden_only_after_a_sentence(self):
        shown, notes = self.run_filter(["A capital da Austrália é Canberra. lem", "brar: uso o Neovim"])
        self.assertEqual((shown.strip(), notes), ("A capital da Austrália é Canberra.", ["uso o Neovim"]))
        shown, notes = self.run_filter(["Ok.\nlembrar: mora em Curitiba\nE mais."])
        self.assertEqual((shown, notes), ("Ok.\nE mais.", ["mora em Curitiba"]))
        for text in ("Pode lembrar: a reunião é amanhã", "Vou lembrar disso, claro.", "Leia o livro"):
            self.assertEqual(self.run_filter([text[:2], text[2:]]), (text, []))

    def test_strip_tool_calls_removes_notes(self):
        self.assertEqual(strip_tool_calls("Ok <lembrar>x</lembrar>"), "Ok")


class AgentRecallTest(TempRecall):
    def test_memory_goes_with_the_question_only(self):
        self.recall.remember_fact("O servidor de casa do usuário é o 10.0.0.5")
        reply = Reply()
        with patch("core.agent.recall", self.recall), patch("core.agent.HISTORY", [{"role": "user", "content": "x"}]):
            question = Agent._recall("qual o ip do meu servidor de casa?", "qual o ip do meu servidor de casa?", reply)
        self.assertIn("10.0.0.5", question)
        self.assertEqual(reply.recalled, 1)
        # Um fato veio da própria pessoa: as anotações desta resposta continuam valendo
        self.assertFalse(reply.outside)

    def test_memory_shows_up_as_a_used_skill(self):
        from core.agent import AgentOutput

        class Seen(AgentOutput):
            def __init__(self):
                self.tools = []

            def tool_start(self, name, args):
                self.tools.append((name, args))

        self.recall.remember_fact("O servidor de casa do usuário é o 10.0.0.5")
        self.recall.remember_turn("qual o ip do servidor de casa?", "O servidor de casa está no 10.0.0.5, pela rede local.")
        seen, reply = Seen(), Reply()
        with patch("core.agent.recall", self.recall), patch("core.agent.HISTORY", [{"role": "user", "content": "x"}]):
            Agent._recall("qual o ip do meu servidor de casa?", "q", reply, seen)
        self.assertEqual(seen.tools, [("memoria", {"lembranças": "1 anotação, 1 conversa"})])
        # Não conta como habilidade do modelo: não muda o cache nem a confiança das anotações
        self.assertEqual(reply.tools, [])

    def test_document_excerpts_make_the_turn_outside(self):
        self.recall.index_document("/d/contrato.pdf", "A multa por rescisão do contrato é de vinte por cento do valor. " * 3)
        reply = Reply()
        with patch("core.agent.recall", self.recall), patch("core.agent.HISTORY", [{"role": "user", "content": "x"}]):
            question = Agent._recall("qual a multa de rescisão do contrato?", "q", reply)
        self.assertIn("contrato.pdf", question)
        self.assertTrue(reply.outside)

    def test_nothing_relevant_leaves_the_question_alone(self):
        with patch("core.agent.recall", self.recall), patch("core.agent.HISTORY", []):
            self.assertEqual(Agent._recall("bom dia, tudo bem?", "bom dia, tudo bem?", Reply()), "bom dia, tudo bem?")


class StudyTest(TempRecall):
    def test_study_and_query_use_the_memory(self):
        from skills.knowledge import skill as knowledge

        folder = self.folder / "estudos"
        folder.mkdir()
        (folder / "redes.md").write_text("O protocolo TCP garante entrega ordenada. " * 40 + "O UDP não garante entrega. " * 40)
        (folder / "so.txt").write_text("Escalonamento de processos no sistema operacional usa filas. " * 30)
        with patch.object(knowledge, "recall", self.recall), patch.object(knowledge.KnowledgeSkill, "LEGACY_FILE", self.folder / "nada.json"):
            skill = knowledge.KnowledgeSkill()
            result = skill.execute(action="study", path=str(folder))
            self.assertIn("2 arquivo(s)", result)
            answer = skill.execute(action="query", question="o UDP garante entrega?")
            self.assertIn("redes.md", answer)
            self.assertIn("UDP", answer)
            self.assertIn(str(folder), skill.execute(action="list"))
            # Estudar de novo a mesma pasta não duplica
            total = self.recall.count(STUDY)
            skill.execute(action="study", path=str(folder))
            self.assertEqual(self.recall.count(STUDY), total)
            skill.execute(action="clear")
            self.assertEqual(self.recall.count(STUDY), 0)
            self.assertIn("vazia", skill.execute(action="query", question="tcp"))


class ActiveDocumentTest(unittest.TestCase):
    def setUp(self):
        self.manager = ActiveDocumentManager.__new__(ActiveDocumentManager)
        self.manager.attached = False

    def test_rare_words_choose_the_page_and_pages_keep_reading_order(self):
        pages = [f"Página {i}. O contrato entre as partes segue válido. " * 20 for i in range(1, 13)]
        pages[9] += " A multa por rescisão antecipada é de 20% do valor."
        self.assertEqual(self.manager._best_pages("qual a multa da rescisão do contrato?", pages, 3000)[-1], 10)
        selected = self.manager._best_pages("contrato multa", pages, 99999)
        self.assertEqual(selected, sorted(selected))
        self.assertIn(10, selected)
        self.assertIn(11, selected)

    def test_text_without_pages_is_split_into_windows(self):
        text = " ".join(f"palavra{i}" for i in range(3000)) + " a cláusula de foro é em Curitiba " + " ".join(f"fim{i}" for i in range(500))
        self.manager._current_doc = {"name": "c.txt", "full_text": text, "pages": [], "fact_card": {}}
        self.assertIn("foro é em Curitiba", self.manager.get_surgical_context("qual o foro da cláusula?"))

    def test_local_files_go_to_the_memory_but_screen_text_does_not(self):
        with patch("memory.recall.recall") as memory, patch("memory.conversations.enabled", return_value=True):
            ActiveDocumentManager._remember("/home/u/a.pdf", "pdf", "texto do arquivo")
            ActiveDocumentManager._remember("", "text", "texto anexado")
            ActiveDocumentManager._remember("/tmp/tela.png", "ocr", "texto da tela")
        memory.index_document.assert_called_once_with("/home/u/a.pdf", "texto do arquivo")

    def test_cache_ttl_ignores_document_older_than_five_minutes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "doc.json"
            cache_file.write_text(json.dumps({"name": "antigo.pdf", "timestamp": 1000.0}), encoding="utf-8")
            with patch("memory.active_context.CACHE_FILE", cache_file), patch("memory.active_context.time.time", return_value=1400.0):
                expired = ActiveDocumentManager()
                self.assertIsNone(expired.get_active_document())
            with patch("memory.active_context.CACHE_FILE", cache_file), patch("memory.active_context.time.time", return_value=1200.0):
                fresh = ActiveDocumentManager()
                self.assertEqual(fresh.get_active_document()["name"], "antigo.pdf")

    def test_clear_emits_state_refresh(self):
        self.manager._current_doc = {"name": "a.pdf"}
        with patch("memory.active_context.CACHE_FILE") as cache, patch("memory.active_context.CACHE_TEXT_FILE") as text_cache, patch("ui.events.emit") as emit:
            cache.exists.return_value = False
            text_cache.exists.return_value = False
            self.manager.clear()
        self.assertIsNone(self.manager.get_active_document())
        emit.assert_called_once_with("state_refresh")

    def test_bridge_state_refresh_triggers_send_state_without_forwarding_event(self):
        from ui.bridge import Bridge

        bridge = Bridge.__new__(Bridge)
        bridge._quiet = False
        with patch.object(bridge, "send_state") as send_state:
            bridge.emit("state_refresh")
        send_state.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
