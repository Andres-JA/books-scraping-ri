import unittest
from types import SimpleNamespace
from src.measure_classical import measure_classical
from src.validation import FIELDS

class TimingTests(unittest.TestCase):
    def test_timing_wraps_preparation_and_parse_and_preserves_missing(self):
        events = []
        def clock():
            events.append("time")
            return len(events)/10
        def verify(raw_dir, key, entry):
            events.append("verify")
            if entry is None:
                raise ValueError("missing capture")
            return b"<html/>"
        def parse(raw, key, url, time):
            events.append("parse")
            return {"doc_id":key,"source_url":url,"scraped_at":time,
                    **dict.fromkeys(FIELDS)}, []
        scraper = SimpleNamespace(verified_html=verify,parse_book=parse)
        docs = [{"doc_id":"a","source_url":"https://example.test/a"},
                {"doc_id":"b","source_url":"https://example.test/b"}]
        rows, logs, errors = measure_classical(docs,{"a": docs[0]},None,scraper=scraper,clock=clock)
        self.assertEqual(events,["time","verify","parse","time","time","verify","time"])
        self.assertEqual(len(rows),2)
        self.assertEqual(logs[0]["status"],"ok")
        self.assertAlmostEqual(logs[0]["elapsed_s"],.3)
        self.assertEqual(logs[1]["status"],"failed")
        self.assertAlmostEqual(logs[1]["elapsed_s"],.2)
        self.assertTrue(all(rows[1][x] is None for x in FIELDS))
        self.assertIsNone(logs[1]["api_cost"])

if __name__ == "__main__":
    unittest.main()
