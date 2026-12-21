"""Deterministic ingestion, parsing, and index reconciliation fixtures."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from langchain_core.documents import Document

from ingest import download, replace_if_changed, source_record
from parse import (attach_provenance, chunk_rules_pdf, flatten_with_page_offsets,
                   page_for_offset, validate_chunks)
from index import build_index
from readiness import assert_ready, index_digests
from rollback import swap_to_backup
from eval_core import source_report


class PipelineTests(unittest.TestCase):
    def test_same_url_pdf_content_change_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "core_rules.pdf"
            old = b"%PDF-1.7\nold"
            new = b"%PDF-1.7\nnew"
            self.assertTrue(replace_if_changed(dest, old))
            previous = source_record("https://example.test/rules.pdf", dest, old, {},
                                     "2026-12-20T00:00:00+00:00", True)
            self.assertTrue(replace_if_changed(dest, new))
            current = source_record(previous["url"], dest, new, previous,
                                    "2026-12-21T00:00:00+00:00", True)
            self.assertNotEqual(previous["sha256"], current["sha256"])
            self.assertEqual(dest.read_bytes(), new)
            self.assertFalse(replace_if_changed(dest, new))
            checked = source_record(previous["url"], dest, new, current,
                                    "2026-12-22T00:00:00+00:00", False)
            self.assertEqual(checked["fetched_at"], current["fetched_at"])
            self.assertNotEqual(checked["checked_at"], current["checked_at"])

    def test_non_pdf_download_rejected_before_replacing_local_source(self):
        response = Mock(content=b"<html>error</html>")
        with patch("ingest.requests.get", return_value=response):
            with self.assertRaisesRegex(ValueError, "not a PDF"):
                download("https://example.test/rules.pdf")

    def test_source_identity_ignores_check_timestamp_but_validates_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "data/raw"
            raw.mkdir(parents=True)
            names = ("core_rules.pdf", "tournament_rules.pdf", "rules_hub.txt")
            for name in names:
                (raw / name).write_bytes(name.encode())
            manifest = {source: {"url": f"https://example.test/{name}",
                                 "filename": name,
                                 "sha256": hashlib.sha256(name.encode()).hexdigest(),
                                 "checked_at": "2026-12-20"}
                        for source, name in zip(("core_rules", "tournament_rules", "rules_hub"), names)}
            path = raw / "manifest.json"
            path.write_text(json.dumps(manifest))
            dataset = {"source_sha256": {name: hashlib.sha256(name.encode()).hexdigest()
                                         for name in names}}
            first = source_report(dataset, root)
            manifest["core_rules"]["checked_at"] = "2026-12-21"
            path.write_text(json.dumps(manifest))
            second = source_report(dataset, root)
            self.assertTrue(first["matches"] and second["matches"])
            self.assertEqual(first["manifest_sha256"], second["manifest_sha256"])
            manifest["core_rules"]["sha256"] = "wrong"
            path.write_text(json.dumps(manifest))
            self.assertFalse(source_report(dataset, root)["matches"])

    def test_parser_preserves_page_and_ignores_inline_cross_reference(self):
        pages = ["Front matter 101. First rule. See rule 318. Cleanups for more information.",
                 "102. Second rule. A table row: A | B. 103. Third rule."]
        with patch("parse.load_pdf_pages", return_value=pages):
            chunks = chunk_rules_pdf(Path("unused.pdf"), "core_rules")
        numbered = [chunk for chunk in chunks if chunk["rule_number"]]
        self.assertEqual([chunk["rule_number"] for chunk in numbered],
                         ["101.", "102.", "103."])
        self.assertEqual([chunk["page"] for chunk in numbered], [0, 1, 1])
        self.assertIn("318. Cleanups", numbered[0]["text"])
        self.assertIn("A | B", numbered[1]["text"])
        flat, offsets = flatten_with_page_offsets(pages)
        self.assertEqual(page_for_offset(flat.index("102. Second"), offsets), 1)

    def test_parser_rejects_empty_and_suspicious_extraction(self):
        with patch("parse.load_pdf_pages", return_value=["", "  "]):
            with self.assertRaisesRegex(ValueError, "no extractable text"):
                chunk_rules_pdf(Path("unused.pdf"), "core_rules")
        chunks = [{"id": "a", "source": "core_rules", "rule_number": "101.",
                   "page": 0, "text": "101. one"}]
        with patch("parse.MIN_SOURCE_CHUNKS", {"core_rules": 2}):
            with self.assertRaisesRegex(ValueError, "minimum"):
                validate_chunks(chunks)
        with patch("parse.MIN_SOURCE_CHUNKS", {"core_rules": 1}):
            self.assertEqual(validate_chunks(chunks), {"core_rules": 1})
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                validate_chunks(chunks + [{**chunks[0], "id": "b"}])
            with self.assertRaisesRegex(ValueError, "unusually long"):
                validate_chunks([{**chunks[0], "text": "x" * 25_001}])

    def test_chunk_provenance_changes_with_content(self):
        manifest = {"core_rules": {"url": "https://example.test/rules.pdf",
                                   "sha256": "abc"}}
        chunks = [{"id": "core_rules-1", "source": "core_rules", "text": "101. one"}]
        attach_provenance(chunks, manifest)
        first = chunks[0]["versioned_id"]
        chunks[0]["text"] = "101. revised"
        attach_provenance(chunks, manifest)
        self.assertNotEqual(first, chunks[0]["versioned_id"])

    def test_metadata_only_update_avoids_reembedding_and_removes_old_keys(self):
        doc = Document(page_content="unchanged", metadata={"id": "a", "source": "core_rules",
                                                           "versioned_id": "a@new"})
        collection = Mock()
        collection.get.side_effect = [
            {"ids": ["a"], "documents": ["unchanged"],
             "metadatas": [{"id": "a", "source": "core_rules", "old": "remove"}]},
            {"ids": ["a"], "documents": ["unchanged"], "metadatas": [doc.metadata]}]
        client = Mock()
        client.get_or_create_collection.return_value = collection
        with tempfile.TemporaryDirectory() as directory, \
             patch("index.PersistentClient", return_value=client), \
             patch("index.Chroma"), \
             patch("index.VoyageAIEmbeddings") as embeddings, \
             patch("index.INDEX_STATE_PATH", Path(directory) / "index_state.json"):
            build_index([doc])
        embeddings.return_value.embed_documents.assert_not_called()
        collection.update.assert_called_once()
        self.assertIsNone(collection.update.call_args.kwargs["metadatas"][0]["old"])
        collection.upsert.assert_not_called()

    def test_reconcile_added_changed_and_removed_rules_in_real_chroma(self):
        from chromadb import PersistentClient
        class FakeEmbeddings:
            def embed_documents(self, texts):
                return [[float(len(text)), 1.0] for text in texts]

        with tempfile.TemporaryDirectory() as directory, \
             patch("index.CHROMA_DIR", Path(directory)), \
             patch("index.INDEX_STATE_PATH", Path(directory) / "index_state.json"), \
             patch("index.Chroma"), \
             patch("index.VoyageAIEmbeddings", return_value=FakeEmbeddings()):
            initial = [Document(page_content="101. old", metadata={"id": "a", "source": "core_rules"}),
                       Document(page_content="102. keep", metadata={"id": "b", "source": "core_rules"})]
            build_index(initial)
            revised = [Document(page_content="102. revised", metadata={"id": "b", "source": "core_rules"}),
                       Document(page_content="103. added", metadata={"id": "c", "source": "core_rules"})]
            build_index(revised)
            stored = PersistentClient(path=directory).get_collection("riftbound_rules").get(
                include=["documents", "metadatas"])
            self.assertEqual(dict(zip(stored["ids"], stored["documents"])),
                             {"b": "102. revised", "c": "103. added"})
            text_sha, meta_sha = index_digests([
                {"id": d.metadata["id"], "text": d.page_content,
                 "source": d.metadata["source"]} for d in revised], stored)
            state = json.loads((Path(directory) / "index_state.json").read_text())
            self.assertEqual((state["index_sha256"], state["metadata_sha256"]),
                             (text_sha, meta_sha))

    def test_rollback_rejects_bad_backup_and_preserves_active(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            active = root / "chroma_db"
            backup = root / "chroma_db_backup_old"
            active.mkdir()
            backup.mkdir()
            (active / "marker").write_text("new")
            (backup / "marker").write_text("old")
            with self.assertRaisesRegex(ValueError, "bad backup"):
                swap_to_backup(active, backup, lambda _: (_ for _ in ()).throw(
                    ValueError("bad backup")))
            self.assertEqual((active / "marker").read_text(), "new")
            displaced = swap_to_backup(active, backup, lambda _: None)
            self.assertEqual((active / "marker").read_text(), "old")
            self.assertEqual((displaced / "marker").read_text(), "new")

    def test_readiness_rejects_stale_source_and_index_text(self):
        from chromadb import PersistentClient
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "data/raw"
            processed = root / "data/processed"
            index_dir = root / "chroma_db"
            raw.mkdir(parents=True)
            processed.mkdir(parents=True)
            source = b"%PDF-1.7\nsource"
            (raw / "core_rules.pdf").write_bytes(source)
            digest = hashlib.sha256(source).hexdigest()
            url = "https://example.test/rules.pdf"
            (raw / "manifest.json").write_text(json.dumps({
                "core_rules": {"filename": "core_rules.pdf", "sha256": digest,
                               "url": url}}))
            chunk = {"id": "core_rules-1", "source": "core_rules",
                     "text": "101. A rule.", "rule_number": "101.", "page": 0,
                     "source_sha256": digest, "source_url": url}
            (processed / "chunks.json").write_text(json.dumps([chunk]))
            metadata = {key: value for key, value in chunk.items() if key != "text"}
            collection = PersistentClient(path=str(index_dir)).get_or_create_collection("rules")
            collection.upsert(ids=[chunk["id"]], embeddings=[[0.1, 0.2]],
                              documents=[chunk["text"]], metadatas=[metadata])
            stored = collection.get(include=["documents", "metadatas"])
            text_sha, meta_sha = index_digests([chunk], stored)
            (index_dir / "index_state.json").write_text(json.dumps({
                "collection": "rules", "embedding_model": "embed-v1",
                "index_sha256": text_sha, "metadata_sha256": meta_sha,
                "chunk_count": 1}))
            assert_ready(index_dir, "rules", "embed-v1", root)
            collection.update(ids=[chunk["id"]], documents=["stale"],
                              embeddings=[[0.1, 0.2]])
            with self.assertRaisesRegex(ValueError, "stale text"):
                assert_ready(index_dir, "rules", "embed-v1", root)
            collection.update(ids=[chunk["id"]], documents=[chunk["text"]],
                              embeddings=[[0.1, 0.2]])
            (raw / "core_rules.pdf").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Source file changed"):
                assert_ready(index_dir, "rules", "embed-v1", root)


if __name__ == "__main__":
    unittest.main()
