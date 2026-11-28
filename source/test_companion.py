import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from companion import anchor, dates, digest, html, links, read_day, selected_edition, subset, write_export


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.day = "2030-03-04"
        folder = self.root / self.day
        handoff = folder / "handoff"
        handoff.mkdir(parents=True)
        db = sqlite3.connect(self.root / "releases.sqlite3")
        db.execute("create table releases(day text,id text,slot integer,due real,sent integer,target text,source text,digest text)")
        entries = []
        self.paths = {}
        pdfs = patch("companion.pdf_texts", side_effect=lambda paths: [p.read_bytes().split(b"\n",1)[1].decode() for p in paths])
        pdfs.start(); self.addCleanup(pdfs.stop)
        for slot, text, sent, due in [(1,'Mara called, “Ready?”',1,101),(2,'Kit said, “Almost.”',1,102),
                                      (3,'The sleeping ducks.',0,90),(4,'A future storm.',1,999)]:
            path = self.root / ("number"+str(slot)+".pdf")
            path.write_bytes(b"%PDF-1.7\n" + text.encode())
            e = dict(id=str(slot),narrator="Kit" if slot==2 else "Mara",text_path=str(slot)+".txt",sha256=digest(text.encode()),
                     private_heading="a private surprise")
            (handoff/e["text_path"]).write_text(text);entries.append(e);self.paths[slot]=path
            db.execute("insert into releases values(?,?,?,?,?,?,?,?)",(self.day,e["id"],slot,due,sent,str(path),str(path),digest(path.read_bytes())))
        db.commit();db.close()
        manifest = handoff/"manifest.json"
        manifest.write_text(json.dumps({"sections":entries,"diaries":[]}))
        audit = folder/"reply-review.json"
        audit.write_text(json.dumps({"entries":{"1":{"pairs":[dict(speaker="Mara",responder="Kit",cue="Ready?",reply="Almost.",reply_entry="2",timing_note="private audit")]}}}))
        (folder/"final-review.json").write_text(json.dumps(dict(status="passed",handoff_sha256=digest(manifest.read_bytes()),reply_review_sha256=digest(audit.read_bytes()))))

    def test_uses_delivery_and_clock(self):
        self.assertEqual(dates(self.root,100),[])
        with patch("companion.illustrations",return_value=[]):
            day=read_day(self.root,self.day,101)
            self.assertEqual([e["slot"] for e in day["entries"]],[1])
            self.assertEqual(day["pairs"],[])
            self.assertEqual(day["cues"][0]["speaker"],"Mara")
            self.assertNotIn("responder",day["cues"][0])
            new=read_day(self.root,self.day,102)
            self.assertEqual(len(new["pairs"]),1)
            serialized=json.dumps(new)
            for secret in ("private audit","a private surprise","sleeping ducks","future storm",str(self.root)):
                self.assertNotIn(secret,serialized)

    def test_archive_text_is_available_without_processing_images(self):
        with patch("companion.illustrations", side_effect=RuntimeError("Image reader unavailable")) as image_reader:
            day = read_day(self.root, self.day, 103, include_images=False)
            self.assertEqual(len(day["entries"]), 2)
            self.assertEqual(len(day["pairs"]), 1)
            image_reader.assert_not_called()

    def test_selected_export_checks_files_and_keeps_only_selected_content(self):
        data=selected_edition(self.root,[self.paths[2]],103)
        self.assertEqual([e["slot"] for e in data["entries"]],[2])
        self.assertEqual(data["pairs"],[])
        with self.assertRaises(ValueError):selected_edition(self.root,[self.paths[4]],103)
        self.paths[1].write_text("changed after release")
        with self.assertRaisesRegex(ValueError,"differs"):selected_edition(self.root,[self.paths[1]],103)

    def test_demo_has_gap_cross_entry_reply_and_shared_picture(self):
        d=json.loads((Path(__file__).parent/"demo.json").read_bytes())
        self.assertEqual([e["slot"] for e in d["entries"]],[n for n in range(1,51) if n!=12])
        limited=subset(d,set(range(1,19)))
        self.assertFalse(limited["images"] or limited["pairs"])
        joined=subset(d,{18,19})
        self.assertEqual(len(joined["images"]),1)
        self.assertEqual(len(joined["pairs"]),1)
        self.assertEqual(subset(d,{19,20})["images"],[])
        self.assertNotIn("Theo’s sketch",html(limited))
        self.assertNotIn("which I counted as a successful test",html(limited))
        self.assertNotIn("data:image/png;base64,",html(limited))
        out=self.root/"cutoff.html";write_export(out,limited)
        self.assertEqual(out.read_text(),html(limited))

    def test_repeat_anchors_and_markup(self):
        self.assertEqual(anchor("Hi Hi",{"cue":"Hi","cue_occurrence":2},"cue")["occurrence"],2)
        self.assertIsNone(anchor("Hi",{"cue":"Hi","cue_occurrence":2},"cue"))
        self.assertNotIn("</script><img",html({"example":"</script><img"}))
        bad={"entries":{"a":{"pairs":[dict(speaker="x",responder="y",cue="no such line",reply="OK")]}}}
        self.assertEqual(links(bad,{"a":1},{"a":"OK"}),[])


if __name__ == "__main__":
    unittest.main()
