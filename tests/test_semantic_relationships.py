import unittest

from semantic_relationships import (_candidate_dependency, _current_review_decisions,
                                    _extract_passage, _local_expression,
                                    _openworld_surface_pairs, _surface_is_entity_like)


class SemanticRelationshipRuleTests(unittest.TestCase):
    def test_local_expression_requires_nearby_mentions(self):
        direct = " was the son of "
        match = __import__("re").search(r"\bson of\b", direct)
        self.assertTrue(_local_expression(direct, match))

        coordinated = " and the son of "
        match = __import__("re").search(r"\bson of\b", coordinated)
        self.assertFalse(_local_expression(coordinated, match))

    def test_parent_direction_and_type_gate(self):
        passage = {
            "id": "passage:test:parent",
            "content": "Abhimanyu was the son of Subhadrā.",
            "section_type": "translation",
            "url": "https://example.invalid/parent",
            "text_sha256": "test-hash",
        }
        mentions = [
            {"entity_id": "child", "status": "resolved", "span": [0, 9], "surface": "Abhimanyu"},
            {"entity_id": "parent", "status": "resolved", "span": [25, 33], "surface": "Subhadrā"},
        ]
        rows, stats = _extract_passage(passage, mentions, {"child": "Personality", "parent": "Personality"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicate"], "PARENT_OF")
        self.assertEqual(rows[0]["subject"], "parent")
        self.assertEqual(rows[0]["object"], "child")
        self.assertEqual(rows[0]["evidence"]["quote"], passage["content"][:33])
        self.assertEqual(stats["emitted"], 1)

    def test_event_participation_requires_event_object(self):
        passage = {
            "id": "passage:test:event",
            "content": "Arjuna fought the Battle of Kurukṣetra.",
            "section_type": "translation",
            "url": "https://example.invalid/event",
            "text_sha256": "test-hash",
        }
        mentions = [
            {"entity_id": "arjuna", "status": "resolved", "span": [0, 6], "surface": "Arjuna"},
            {"entity_id": "battle", "status": "resolved", "span": [18, 38], "surface": "Battle of Kurukṣetra"},
        ]
        rows, _ = _extract_passage(passage, mentions, {"arjuna": "Personality", "battle": "Event"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicate"], "PARTICIPATES_IN")

    def test_negated_parent_is_not_positive(self):
        text = "A was not the father of B."
        mentions = [
            {"entity_id": "a", "status": "resolved", "span": [0, 1], "surface": "A"},
            {"entity_id": "b", "status": "resolved", "span": [24, 25], "surface": "B"},
        ]
        rows, _ = _extract_passage(
            {"id": "passage:test:neg-parent", "content": text, "section_type": "purport",
             "url": "https://example.invalid/neg-parent", "text_sha256": "hash"},
            mentions, {"a": "Personality", "b": "Personality"})
        self.assertFalse(rows)

    def test_friend_of_sons_clause_is_not_parent_relation(self):
        text = "X is the friend of the son of Y."
        mentions = [
            {"entity_id": "x", "status": "resolved", "span": [0, 1], "surface": "X"},
            {"entity_id": "y", "status": "resolved", "span": [31, 32], "surface": "Y"},
        ]
        rows, _ = _extract_passage(
            {"id": "passage:test:friend-son", "content": text, "section_type": "purport",
             "url": "https://example.invalid/friend-son", "text_sha256": "hash"},
            mentions, {"x": "Personality", "y": "Personality"})
        self.assertFalse([row for row in rows if row["predicate"] == "PARENT_OF"])

    def test_instruction_is_not_teacher_disciple_identity(self):
        text = "The master instructed the servant to go."
        mentions = [
            {"entity_id": "master", "status": "resolved", "span": [4, 10], "surface": "master"},
            {"entity_id": "servant", "status": "resolved", "span": [26, 33], "surface": "servant"},
        ]
        rows, _ = _extract_passage(
            {"id": "passage:test:instruction", "content": text, "section_type": "translation",
             "url": "https://example.invalid/instruction", "text_sha256": "hash"},
            mentions, {"master": "Personality", "servant": "Personality"})
        self.assertFalse([row for row in rows if row["predicate"] == "TEACHER_OF"])
        self.assertEqual([(row["subject"], row["object"]) for row in rows if row["predicate"] == "INSTRUCTS"],
                         [("master", "servant")])

    def test_negated_devotion_is_not_positive(self):
        text = "X is not a devotee of Y."
        mentions = [
            {"entity_id": "x", "status": "resolved", "span": [0, 1], "surface": "X"},
            {"entity_id": "y", "status": "resolved", "span": [23, 24], "surface": "Y"},
        ]
        rows, _ = _extract_passage(
            {"id": "passage:test:neg-devotion", "content": text, "section_type": "purport",
             "url": "https://example.invalid/neg-devotion", "text_sha256": "hash"},
            mentions, {"x": "Personality", "y": "Personality"})
        self.assertFalse([row for row in rows if row["predicate"] == "DEVOTEE_OF"])

    def test_reversed_instruction_keeps_surface_qualifiers_aligned(self):
        text = "B was instructed by A."
        mentions = [
            {"entity_id": "b", "status": "resolved", "span": [0, 1], "surface": "B"},
            {"entity_id": "a", "status": "resolved", "span": [21, 22], "surface": "A"},
        ]
        rows, _ = _extract_passage(
            {"id": "passage:test:reverse", "content": text, "section_type": "translation",
             "url": "https://example.invalid/reverse", "text_sha256": "hash"},
            mentions, {"a": "Personality", "b": "Personality"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicate"], "INSTRUCTS")
        self.assertEqual(rows[0]["subject"], "a")
        self.assertEqual(rows[0]["object"], "b")
        self.assertEqual(rows[0]["qualifiers"]["subject_surface"], "A")
        self.assertEqual(rows[0]["qualifiers"]["object_surface"], "B")

    def test_open_world_parent_endpoint_uses_grammatical_parent(self):
        row = {"predicate": "PARENT_OF", "evidence": {
            "quote": "Pariksit, the son of Abhimanyu"}}
        pairs = _openworld_surface_pairs(row)
        self.assertTrue(any(pair[0] == "Abhimanyu" and pair[1] == "Pariksit" for pair in pairs))

    def test_open_world_parent_endpoint_recovers_missing_parent(self):
        row = {"predicate": "PARENT_OF", "evidence": {
            "quote": "Vyasedeva, the son of Parasara"}}
        pairs = _openworld_surface_pairs(row)
        self.assertTrue(any(pair[0] == "Parasara" and pair[1] == "Vyasedeva" for pair in pairs))

    def test_open_world_devotion_endpoint_avoids_nearest_seed(self):
        row = {"predicate": "DEVOTEE_OF", "evidence": {
            "quote": "Brahma, Ravana was a devotee of Lord Siva"}}
        pairs = _openworld_surface_pairs(row)
        self.assertTrue(any(pair[0] == "Ravana" and pair[1] == "Lord Siva" for pair in pairs))

    def test_ordinal_appositive_is_not_an_entity_endpoint(self):
        row = {"predicate": "PARENT_OF", "evidence": {
            "quote": "ARJUNA: Third son of Pāṇḍu"}}
        self.assertFalse(_surface_is_entity_like("Third"))
        self.assertFalse(any(pair[1] == "Third" for pair in _openworld_surface_pairs(row)))

    def test_assertion_dependency_ignores_unrelated_passage(self):
        passage = {"id": "p1", "text_sha256": "hash-p1", "content": "A is the father of B."}
        candidate = {
            "id": "candidate-1", "subject": "a", "predicate": "PARENT_OF", "object": "b",
            "source_passage_id": "p1",
            "evidence": {"passage_id": "p1", "text_sha256": "hash-p1", "span": [0, 19],
                         "quote": "A is the father of B."},
        }
        entity_types = {"a": "Personality", "b": "Personality"}
        first = _candidate_dependency(candidate, {"p1": passage}, entity_types)
        second = _candidate_dependency(
            candidate,
            {"p1": passage, "unrelated": {"id": "unrelated", "text_sha256": "hash-new", "content": "Unrelated."}},
            entity_types,
        )
        self.assertEqual(first["dependency_sha256"], second["dependency_sha256"])
        changed = dict(passage, text_sha256="changed-hash")
        third = _candidate_dependency(candidate, {"p1": changed}, entity_types)
        self.assertNotEqual(first["dependency_sha256"], third["dependency_sha256"])

    def test_review_ledger_uses_supersession_not_sorted_row_order(self):
        decisions = [
            {"id": "relationship-decision:z-old", "candidate_id": "candidate-1",
             "decision": "accept_provisional"},
            {"id": "relationship-decision:a-refresh", "candidate_id": "candidate-1",
             "decision": "accept_provisional", "approval_dependency": {"dependency_sha256": "bound"},
             "supersedes_decision_id": "relationship-decision:z-old"},
        ]
        latest = _current_review_decisions(decisions, None, {"candidate-1"})
        self.assertEqual(latest["candidate-1"]["id"], "relationship-decision:a-refresh")


if __name__ == "__main__":
    unittest.main()
