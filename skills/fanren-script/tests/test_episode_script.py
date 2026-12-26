import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/episode_script.py"
spec=importlib.util.spec_from_file_location("episode_script", SCRIPT)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class TestCandidate(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.meta=self.root/"episode.json"; self.meta.write_text(json.dumps({"episode_id":"12-XX","script_version":"v1","title":"古阵","couplet":["石阶回首见风云","一语探知旧阵疑"]}),encoding="utf-8")
        self.roles=self.root/"roles.json"; self.roles.write_text(json.dumps({"character_ids":["NARRATOR","C001","C002"]}),encoding="utf-8")
        self.tsv=self.root/"turns.tsv"
        self.rows=[
            ["P001","NARRATOR","石门开了。","narration","","","平稳","body"],
            ["P002","C001","且慢！","dialogue","D01","警觉","原词完整","body"],
            ["P003","NARRATOR","他抬手。","narrator_aside","D01","","","body"],
            ["P004","C001","听我说（不急）。","dialogue","D01","","","body"],
            ["P005","C002","明白。","dialogue","D02","","","body"]]
        self.write_rows(self.rows)
        raw=self.root/"raw";raw.mkdir()
        for key in ("before","body","after"): (raw/f"{key}.txt").write_text(key,encoding="utf-8")
        self.source_spec=self.root/"source-spec.json"
        self.source_spec.write_text(json.dumps({"edition":"test","source_ref":"synthetic","entries":[
            {"id":key,"region":key,"path":f"{key}.txt","start":"p1","end":"p1",
             "expected_sha256": m.filehash(raw/f"{key}.txt")} for key in ("before","body","after")]}),encoding="utf-8")
        self.manifest=self.root/"source-manifest.json"
        self.manifest.write_bytes(m.dump(m.source_manifest(self.source_spec,raw)))

    def write_rows(self,rows):
        with self.tsv.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f,delimiter="\t")
            w.writerow(["id","character_id","text","kind","dialogue_turn_id","emotion","instruction","source_refs"])
            w.writerows(rows)
    def cli(self,*args):
        return subprocess.run([sys.executable,str(SCRIPT),*map(str,args)],capture_output=True,text=True)
    def compile(self, name, *extra):
        return self.cli("compile","--meta",self.meta,"--roles",self.roles,"--turns",self.tsv,"--sources",self.manifest,"--cpm",300,"--out",self.root/name,*extra)

    def test_valid_candidate_and_exact_projection(self):
        r=self.compile("v1");self.assertEqual(r.returncode,0,r.stderr)
        c=self.root/"v1"
        receipt=json.loads(r.stdout)
        self.assertEqual(receipt["turns_sha256"],m.filehash(c/"turns.json"))
        self.assertEqual(receipt["spoken_sha256"],m.filehash(c/"spoken.txt"))
        data=json.loads((c/"turns.json").read_text())
        self.assertFalse(data["production_authorized"])
        self.assertEqual(data["turns"][3]["dialogue_turn_id"],"D01")
        plain=(c/"spoken.txt").read_text()
        self.assertEqual(plain,"".join(row[2]+"\n" for row in self.rows))
        self.assertNotIn("原词完整",plain)
        ranges=json.loads((c/"offsets.json").read_text())["ranges"]
        for i,item in enumerate(ranges): self.assertEqual(plain[item["start"]:item["end"]],self.rows[i][2])
        self.assertEqual(self.cli("verify",c).returncode,0)

    def test_tampered_candidate_rejected(self):
        self.assertEqual(self.compile("v1").returncode,0)
        c=self.root/"v1";(c/"spoken.txt").write_text("wrong")
        self.assertNotEqual(self.cli("verify",c).returncode,0)

    def test_replaced_preview_even_with_updated_manifest(self):
        self.assertEqual(self.compile("v1").returncode, 0)
        c = self.root/"v1"
        preview = c/"annotated-preview.txt"
        preview.write_bytes(b"unrelated version")
        f = c/"manifest.json"
        manifest = json.loads(f.read_bytes())
        row = next(r for r in manifest["files"] if r["path"] == preview.name)
        row.update(bytes=preview.stat().st_size, sha256=m.filehash(preview))
        f.write_bytes(m.dump(manifest))
        self.assertIn("preview differs", self.cli("verify", c).stderr)

    def test_lost_source_and_wrong_submission(self):
        self.assertEqual(self.compile("v1").returncode, 0)
        c = self.root/"v1"
        digest = m.filehash(c/"turns.json")
        self.assertEqual(self.cli("verify", c, "--turns-sha256", digest).returncode, 0)
        self.assertNotEqual(self.cli("verify", c, "--turns-sha256", "0"*64).returncode, 0)
        f = c/"manifest.json"
        manifest = json.loads(f.read_bytes())
        manifest["files"] = [r for r in manifest["files"] if r["path"] != "source-manifest.json"]
        f.write_bytes(m.dump(manifest))
        (c/"source-manifest.json").rename(self.root/"removed.json")
        self.assertNotEqual(self.cli("verify", c).returncode, 0)

    def test_no_overwrite(self):
        self.assertEqual(self.compile("same").returncode,0)
        d=m.filehash(self.root/"same/turns.json")
        self.assertNotEqual(self.compile("same").returncode,0)
        self.assertEqual(m.filehash(self.root/"same/turns.json"),d)

    def test_duplicate_unknown_empty_tag_rejected(self):
        for j, field, value in [(1,0,"P001"),(1,1,"MISSING"),(1,2,""),(1,2,"【C001／开始】错")]:
            rows=[r[:] for r in self.rows];rows[j][field]=value;self.write_rows(rows)
            self.assertNotEqual(self.compile("invalid").returncode,0)

    def test_aside_must_resume(self):
        rows=[r[:] for r in self.rows];rows[3][1]="C002";self.write_rows(rows)
        self.assertNotEqual(self.compile("invalid").returncode,0)
        self.write_rows(self.rows[:3])
        self.assertNotEqual(self.compile("invalid").returncode,0)

    def test_closed_dialogue_cannot_revive(self):
        rows=self.rows+[["P006","C001","再说一遍。","dialogue","D01","","","body"]]
        self.write_rows(rows)
        self.assertNotEqual(self.compile("invalid").returncode,0)

    def test_anchor_not_body(self):
        rows=[r[:] for r in self.rows];rows[0][-1]="before";self.write_rows(rows)
        self.assertNotEqual(self.compile("invalid").returncode,0)

    def test_hash_mismatch_source(self):
        (self.root/"raw/body.txt").write_text("tampered")
        self.assertNotEqual(self.cli("sources","--root",self.root/"raw","--spec",self.source_spec,"--out",self.root/"bad.json").returncode,0)
        self.assertFalse((self.root/"bad.json").exists())

    def test_revision_checks_both_submission_and_review(self):
        old = self.root/"first"
        self.assertEqual(self.compile("first").returncode, 0)
        meta = json.loads(self.meta.read_bytes())
        meta["script_version"] = "v2"
        self.meta.write_text(json.dumps(meta))
        self.assertIn("unchanged", self.compile("empty", "--previous", old).stderr)
        self.assertNotEqual(self.compile("unbound").returncode, 0)
        self.rows[4][1] = "C001"
        self.write_rows(self.rows)
        for version in ("v1", "v3", "v02", "v0", "candidate-v2"):
            meta["script_version"] = version
            self.meta.write_text(json.dumps(meta))
            self.assertIn("expected script_version v2", self.compile("bad", "--previous", old).stderr)
            self.assertFalse((self.root/"bad").exists())
        meta["script_version"] = "v2"
        self.meta.write_text(json.dumps(meta))
        result = self.compile("second", "--previous", old)
        self.assertEqual(result.returncode, 0, result.stderr)
        new = self.root/"second"
        self.assertEqual((old/"spoken.txt").read_bytes(), (new/"spoken.txt").read_bytes())
        self.assertTrue(json.loads(self.cli("verify", new, "--previous", old).stdout)["revision_checked"])
        self.assertNotEqual(self.cli("verify", old, "--previous", new).returncode, 0)
        meta.update(episode_id="99-07", script_version="v3")
        self.meta.write_text(json.dumps(meta))
        self.assertIn("another episode", self.compile("other", "--previous", new).stderr)

    def test_history_readable_but_same_number_not_a_revision(self):
        self.assertEqual(self.compile("first").returncode, 0)
        self.rows[0][2] = "石门合上了。"
        self.write_rows(self.rows)
        self.assertEqual(self.compile("other").returncode, 0)
        old, other = self.root/"first", self.root/"other"
        self.assertEqual(self.cli("diff", old, other).returncode, 0)
        self.assertIn("expected script_version v2", self.cli("verify", other, "--previous", old).stderr)

    def test_diff_preserves_version_and_field_change(self):
        self.assertEqual(self.compile("v1").returncode,0)
        meta=json.loads(self.meta.read_text());meta["script_version"]="v2";self.meta.write_text(json.dumps(meta))
        rows=[r[:] for r in self.rows];rows[3][2]="听我说。";self.write_rows(rows)
        self.assertEqual(self.compile("v2","--previous",self.root/"v1").returncode,0)
        r=self.cli("diff",self.root/"v1",self.root/"v2");self.assertEqual(r.returncode,0,r.stderr)
        d=json.loads(r.stdout);self.assertTrue(d["spoken_changed"])
        self.assertEqual(d["changed"],[{"id":"P004","changed_fields":["text"]}])
        self.assertFalse(d["production_authorized"])

    def project(self, mode):
        return subprocess.run([sys.executable, str(SCRIPT.with_name("project_tsv.py")), mode,
                               self.root/"v1", "--meta", self.meta, "--roles", self.roles,
                               "--turns", self.tsv, "--out", self.root/"projection"],
                              text=True, capture_output=True)

    def test_projection_utf8_and_readback(self):
        self.rows[0][2] = "走吧。"
        self.rows[1][2] = "好𠮷！"
        self.rows[2][6] = "插叙"
        self.rows[3][6] = "放慢"
        self.rows[4][6] = "坚定"
        self.write_rows(self.rows)
        self.assertEqual(self.compile("v1").returncode, 0)
        result = self.project("export")
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root/"projection/mapping.json"
        mapping = json.loads(path.read_bytes())
        self.assertIsNone(mapping["grant"])
        self.assertEqual([(r["start_byte"], r["end_exclusive"]) for r in mapping["turns"][:2]],
                         [(0, 9), (10, 20)])
        self.assertEqual(self.project("verify").returncode, 0)
        self.assertNotEqual(self.project("export").returncode, 0)
        mapping["turns"][0]["end_exclusive"] = 3
        path.write_bytes(m.dump(mapping))
        self.assertNotEqual(self.project("verify").returncode, 0)

    def test_projection_requires_source_direction_and_same_input(self):
        self.assertEqual(self.compile("v1").returncode, 0)
        self.assertIn("direction", self.project("export").stderr)
        self.rows[3][6] = "紧张"
        self.write_rows(self.rows)
        self.assertIn("inputs differ", self.project("export").stderr)
        self.assertFalse((self.root/"projection").exists())

    def test_epub_real_spine_order(self):
        e=self.root/"sample.epub"
        with zipfile.ZipFile(e,"w") as z:
            z.writestr("META-INF/container.xml","<container><rootfiles><rootfile full-path='OEBPS/book.opf'/></rootfiles></container>")
            z.writestr("OEBPS/book.opf","<package><manifest><item id='f' href='first.xhtml' media-type='application/xhtml+xml'/><item id='s' href='second.xhtml' media-type='application/xhtml+xml'/></manifest><spine><itemref idref='s'/><itemref idref='f'/></spine></package>")
            z.writestr("OEBPS/first.xhtml","<html><body><h2>First filename</h2><p>Body</p></body></html>")
            z.writestr("OEBPS/second.xhtml","<html><body><h2>Second filename</h2><p>段一</p><p>段<span>二</span></p></body></html>")
        out=self.root/"index.json"
        r=self.cli("epub-index","--epub",e,"--out",out);self.assertEqual(r.returncode,0,r.stderr)
        d=json.loads(out.read_text())
        self.assertEqual([x["idref"] for x in d["items"]],["s","f"])
        self.assertEqual(d["items"][0]["paragraph_count"],2)
        self.assertEqual(d["items"][0]["paragraphs"][1]["sha256"],m.digest("段二".encode()))
        self.assertEqual(d["chapter_mapping"],"not_inferred")

    def test_estimate_never_actual(self):
        d=m.estimate([{"text":"字"*10000+"。"}],300,.3)
        self.assertTrue(d["over_1200_estimate"]);self.assertIsNone(d["actual_audio_seconds"])

if __name__=="__main__": unittest.main()
