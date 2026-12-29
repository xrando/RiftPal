"""Check rule-specific completion only fires with supporting retrieved text."""

import unittest

from langchain_core.documents import Document

from rag_chain import complete_source_backed_ruling


class AnswerCompletionTests(unittest.TestCase):
    def test_combat_completion_requires_both_steps(self):
        question = "How does combat work?"
        answer = "Combat has a Showdown and Damage step (Rule 466.1, Rule 467.1)."
        showdown = Document(
            page_content="466.2.c. Establish who is Attacker and who is Defender.",
            metadata={"source": "core_rules"},
        )
        damage = Document(
            page_content=(
                "467.1. If both sides have units, proceed. 467.2.c. Starting with the "
                "Attacker, assign damage. 467.2.c.1.a. Deal damage simultaneously."
            ),
            metadata={"source": "core_rules"},
        )
        completed = complete_source_backed_ruling(question, answer, [showdown, damage])
        self.assertIn("assigns damage", completed)
        self.assertIn("simultaneously", completed)
        self.assertEqual(complete_source_backed_ruling(question, answer, [showdown]), answer)
        imprecise = "The attacker assigns damage, then it is dealt simultaneously (Rule 467.2.c.1)."
        self.assertIn(
            "Rule 467.2.c.1.a",
            complete_source_backed_ruling(question, imprecise, [showdown, damage]),
        )

    def test_death_order_requires_precise_source(self):
        question = "What happens when a unit dies?"
        answer = "It goes to the trash (Rule 429.1)."
        doc = Document(
            page_content=(
                "429.1. Killing is the action of a permanent going to the trash from the board. "
                "429.1.a.1.b. When a unit with a Deathknell is killed by a Kill Instruction, "
                "its ability goes on the chain first."
            ),
            metadata={"source": "core_rules"},
        )
        completed = complete_source_backed_ruling(question, answer, [doc])
        self.assertIn("Rule 429.1.a.1.b", completed)
        self.assertEqual(complete_source_backed_ruling(question, answer, []), answer)

    def test_banned_list_location_requires_hub_and_rule(self):
        question = "How do I check whether a card is on the banned list?"
        answer = "It is on the banned list (Rule 601.2.d.1)."
        hub = Document(
            page_content="Constructed Format Legality. The following are banned from play.",
            metadata={"source": "rules_hub"},
        )
        rule = Document(
            page_content="601.2.d.1. Riftbound's list of banned cards can be found here.",
            metadata={"source": "tournament_rules"},
        )
        completed = complete_source_backed_ruling(question, answer, [hub, rule])
        self.assertIn("Rules Hub", completed)
        self.assertEqual(complete_source_backed_ruling(question, answer, [rule]), answer)


if __name__ == "__main__":
    unittest.main()
