import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from fontTools.ttLib import TTFont

SCRIPT = Path(__file__).resolve().parents[1]/"scripts"/"cover.py"

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class CoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        fp=Path(os.environ.get("COVER_TEST_FONT","/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"))
        if not fp.is_file():
            self.skipTest("set COVER_TEST_FONT to an existing CJK font")
        i=int(os.environ.get("COVER_TEST_FONT_INDEX","2"))
        # Synthetic evidence solely for isolated tests; not a project authorization.
        lp=self.root/"test-license.txt"
        lp.write_text("synthetic fixture: not a license or production assertion")
        self.obj={"episode_id":"12-01","version":"synthetic-r1","program":"脚滑的小子",
                  "chapter":"示例篇","title":"善意示例","couplet":["山门灯火照归人","云海风声传旧事"],
                  "story_ref":"fixture only","main_action":"synthetic geometric shapes",
                  "reference_ref":"fixture only","asset_rights_ref":"fixture only",
                  "source_relation_ref":"fixture only",
                  "font":{"path":str(fp),"sha256":sha(fp),"family":"synthetic CJK fixture",
                          "weight":"fixture","version":"fixture","source_url":"fixture only",
                          "license_path":str(lp),"license_sha256":sha(lp),"license_name":"fixture only",
                          "rights_ref":"fixture only","commercial_use_confirmed":True,
                          "open_source_confirmed":True,"face_index":i}}
        self.spec=self.root/"spec.json"
        self.save()
        im=Image.new("RGB",(640,640),(17,37,54))
        ImageDraw.Draw(im).rectangle((230,260,415,470), fill=(80,119,135))
        self.base=self.root/"base.png"
        im.save(self.base)
        self.out=self.root/"candidate"

    def save(self):
        self.spec.write_text(json.dumps(self.obj,ensure_ascii=False),encoding="utf-8")

    def cli(self,*args,ok=True):
        r=subprocess.run([sys.executable,"-B",str(SCRIPT),*map(str,args)],
                         capture_output=True,text=True)
        if ok:
            self.assertEqual(r.returncode,0,r.stderr)
            return json.loads(r.stdout)
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        return json.loads(r.stderr)

    def test_render_verify_and_no_overwrite(self):
        self.assertEqual(self.cli("preflight","--spec",self.spec)["mechanical"],"PASS")
        m=self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out)
        self.assertEqual(m["status"]["visual"],"UNREVIEWED")
        self.assertEqual(m["status"]["image_generation"],"NOT_PERFORMED")
        self.assertEqual(sha(self.base),sha(self.out/"masked-source.png"))
        with Image.open(self.out/"titled-160.png") as im:
            self.assertEqual(im.size,(160,160))
        self.assertEqual(self.cli("verify","--package",self.out)["mechanical"],"PASS")
        original_hash=sha(self.out/"manifest.json")
        self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out,ok=False)
        self.assertEqual(original_hash,sha(self.out/"manifest.json"))
        (self.out/"titled-160.png").write_bytes(b"tampered")
        self.assertIn("mismatch",self.cli("verify","--package",self.out,ok=False)["error"])

    def test_title_priority_and_independent_script(self):
        self.obj.update(title="灯与桥",couplet=["夜里蓝桥断裂了","小舟举灯提醒人"])
        self.save()
        script=self.root/"turns.json"
        script.write_bytes(self.spec.read_bytes())
        args=["--spec",self.spec,"--script",script]
        m=self.cli("render",*args,"--base",self.base,"--out",self.out)
        metrics=m["layout"]
        self.assertEqual(metrics["line1"]["font_px"],metrics["line2"]["font_px"])
        self.assertGreater(metrics["title"]["ink_height_at_160"],metrics["line1"]["ink_height_at_160"])
        self.assertGreater(metrics["title"]["tracking_px"],0)
        with Image.open(self.out/"layout-overlay.png") as layer:
            for region in ((8,17,35,50),(97,45,128,68),(5,302,19,341)):
                self.assertIsNotNone(layer.getchannel("A").crop(region).getbbox())
        result=self.cli("verify","--package",self.out,*args)
        self.assertTrue(result["script_checked"] and result["rerender_checked"])
        self.assertEqual(result["visual"],"UNREVIEWED")
        # One substituted Han glyph evades the seven-character count.
        self.obj["couplet"][0]="夜里蓝桥断裂时"
        script.write_text(json.dumps(self.obj))
        self.assertIn("script mismatch",self.cli("verify","--package",self.out,*args,ok=False)["error"])

    def test_small_title_and_overlay_contact_are_review_flags(self):
        self.obj.update(title="不宜硬塞在单行标题框里的超长模拟标题",
                        focus_boxes={"lantern":[0.46,0.92,0.55,0.96]})
        self.save()
        self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out)
        result=self.cli("verify","--package",self.out,"--spec",self.spec)
        self.assertEqual(result["visual"],"UNREVIEWED")
        self.assertTrue(any("hierarchy" in r for r in result["review_flags"]))
        self.assertTrue(any("small lettering" in r for r in result["review_flags"]))
        self.assertTrue(any("lantern" in r for r in result["review_flags"]))

    def test_render_rejects_rebound_label_and_out_of_bounds(self):
        m=self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out)
        # Keep pixels and all file digests, substitute a different brief and manifest.
        self.obj["title"]="另一标题"
        self.save()
        m["spec"]["title"]=self.obj["title"]
        path=self.out/"manifest.json"
        path.write_text(json.dumps(m))
        self.assertIn("render mismatch",self.cli("verify","--package",self.out,"--spec",self.spec,ok=False)["error"])
        m["layout"]["title"]["ink_box"][2]=640
        path.write_text(json.dumps(m))
        self.assertIn("outside region",self.cli("verify","--package",self.out,ok=False)["error"])

    def test_visual_counterexamples_do_not_auto_pass(self):
        # A block on the left should hold a yellow lamp. Exercise wrong owner and hidden prop.
        self.obj.update(title="灯与桥",main_action="左侧蓝方块托黄灯，右侧红方块未持灯")
        self.save()
        for name, lamp in [("reference",180),("reversed",460),("hidden",None)]:
            im=Image.new("RGB",(640,640),(10,29,52))
            draw=ImageDraw.Draw(im)
            draw.rectangle((138,322,222,438),fill="#518fce")
            draw.rectangle((418,322,502,438),fill="#bd5846")
            if lamp is not None:
                draw.ellipse((lamp-30,262,lamp+30,322),fill="#ffea7b")
            im.save(self.base)
            dest=self.root/name
            self.cli("render","--spec",self.spec,"--base",self.base,"--out",dest)
            check=self.cli("verify","--package",dest,"--spec",self.spec)
            self.assertEqual(check["mechanical"],"PASS")
            self.assertEqual(check["visual"],"UNREVIEWED")
            with Image.open(dest/"masked-160.png") as small:
                for x in (180,460):
                    self.assertEqual(small.getpixel((x//4,73))[0]>200, x==lamp)

    def test_invalid_couplet_and_font(self):
        self.obj["couplet"][0]="六字不够七"
        self.save()
        self.assertIn("seven",self.cli("preflight","--spec",self.spec,ok=False)["error"])
        self.obj["couplet"][0]="山门灯火照归人"
        self.obj["title"]="坏字形"+chr(0x10348)
        self.save()
        self.assertIn("missing glyph",self.cli("preflight","--spec",self.spec,ok=False)["error"])
        self.obj["title"]="示例"
        self.obj["font"]["sha256"]="0"*64
        self.save()
        self.assertIn("mismatch",self.cli("preflight","--spec",self.spec,ok=False)["error"])

    def test_invalid_rectangle_and_export(self):
        rect=self.root/"rect.png"
        Image.new("RGB",(320,640)).save(rect)
        self.cli("render","--spec",self.spec,"--base",rect,"--out",self.out,ok=False)
        self.assertFalse(self.out.exists())
        self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out)
        next_dir=self.root/"candidate2"
        source=self.out/"layout-overlay.png"
        m=self.cli("export","--spec",self.spec,"--original",self.out/"original.png",
                   "--masked",self.base,"--source",source,"--out",next_dir)
        self.assertEqual(m["status"]["same_source"],"SUPPLIED_RELATION_UNVERIFIED")
        self.assertEqual(sha(next_dir/"original.png"),sha(self.out/"original.png"))
        self.assertEqual(self.cli("verify","--package",next_dir)["visual"],"UNREVIEWED")

    def test_omitted_files_and_changed_brief(self):
        m=self.cli("render","--spec",self.spec,"--base",self.base,"--out",self.out)
        self.cli("verify","--package",self.out,"--spec",self.spec)
        self.obj["version"]="wrong"
        self.save()
        self.cli("verify","--package",self.out,"--spec",self.spec,ok=False)
        del m["files"]["layout.json"]
        (self.out/"layout.json").unlink()
        (self.out/"manifest.json").write_text(json.dumps(m))
        self.cli("verify","--package",self.out,ok=False)
        dest=self.root/"export"
        m=self.cli("export","--spec",self.spec,"--original",self.out/"original.png",
                   "--masked",self.base,"--source",self.out/"layout-overlay.png","--out",dest)
        (dest/"editable-source.png").unlink()
        self.cli("verify","--package",dest,ok=False)
        del m["files"]["editable-source.png"]
        (dest/"manifest.json").write_text(json.dumps(m))
        self.cli("verify","--package",dest,ok=False)


class CharacterTests(unittest.TestCase):
    def test_illustration_is_not_cover_or_character(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            art=root/"scene.png"
            Image.new("RGB",(600,360)).save(art)
            spec=root/"brief.json"
            card=dict(episode_id="98-02",main_action="灯亮",evidence="fixture",required="灯",
                      forbidden="遮挡",delta="夜",version="r1",usage="模拟插画",rights="fixture",
                      art={"path":"scene.png","sha256":sha(art)})
            spec.write_text(json.dumps(card))
            out=root/"ill"
            def call(mode):
                args=["--out",out] if mode=="illustration" else ["--package",out]
                if mode!="verify":
                    args+=["--spec",spec]
                return subprocess.run([sys.executable,"-B",str(SCRIPT),mode,*args],capture_output=True).returncode
            self.assertEqual(call("illustration"),0)
            self.assertEqual(call("illustration-check"),0)
            self.assertEqual((out/"art.png").read_bytes(),art.read_bytes())
            self.assertNotEqual(call("verify"),0)
            self.assertNotEqual(call("character-check"),0)
            card["main_action"]="画错动作"
            spec.write_text(json.dumps(card))
            self.assertNotEqual(call("illustration-check"),0)

    def test_character_only(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            art=root/"fixture.png"
            Image.new("RGB",(92,170)).save(art)
            spec=root/"source.json"
            card=dict(identity="A",stage="B",evidence="C",required="D",forbidden="E",
                      delta="F",version="r1",usage="fixture",rights="fixture",
                      art={"path":"fixture.png","sha256":sha(art)})
            spec.write_text(json.dumps(card))
            out=root/"candidate"
            cmd=[sys.executable,"-B",str(SCRIPT)]
            subprocess.run(cmd+["character","--spec",spec,"--out",out],check=True,capture_output=True)
            self.assertEqual({p.name for p in out.iterdir()},{"art.png","source.json"})
            check=cmd+["character-check","--spec",spec,"--package",out]
            self.assertEqual(subprocess.run(check,capture_output=True).returncode,0)
            (out/"art.png").write_bytes(b"changed")
            self.assertEqual(subprocess.run(check,capture_output=True).returncode,2)


if __name__=="__main__":
    unittest.main()
