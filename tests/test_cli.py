import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from marketfill_audit.cli import main


def invoke(*arguments):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        main(arguments)
    return output.getvalue()


class CommandLineTests(unittest.TestCase):
    def test_csv_capture_matches_packaged_case(self):
        claim = json.loads(invoke("example", "paired-quote", "--without-books"))
        books = json.loads(invoke("example", "paired-quote"))["snapshots"]
        with tempfile.TemporaryDirectory() as workspace:
            claim_path = Path(workspace) / "claim.json"
            claim_path.write_text(json.dumps(claim), encoding="utf-8")
            book_path = Path(workspace) / "books.csv"
            with book_path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["snapshot_id", "leg", "event_ms", "received_ms", "side", "price", "size"])
                for ident, book in enumerate(books):
                    for side in ("bid", "ask"):
                        for price, size in book[side + "s"]:
                            writer.writerow([str(ident), book["leg"], book["event_ms"],
                                             book["received_ms"], side, price, size])
            audited = json.loads(invoke("audit", str(claim_path), "--books", str(book_path), "--format", "json"))
        self.assertEqual(audited, json.loads(invoke("demo", "--format", "json")))
        row = audited["decisions"][0]["comparisons"][0]
        self.assertEqual((row["event_worst_net"], row["receipt_worst_net"]), ("0.4", "-0.3"))
        self.assertEqual(row["clock_witness"]["late_by_ms"], 80)

    def test_payroll_csv_preserves_replacement_evidence(self):
        rows = list(csv.DictReader(io.StringIO(invoke("demo", "payroll", "--format", "csv"))))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["original_value"], "229000")
        self.assertEqual(json.loads(rows[0]["replacement_candidates"])[0]["value"], "353000")
