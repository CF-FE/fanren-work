#!/usr/bin/env python3
"""Offline cover typesetting and deterministic artifact checks; no business writes."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageChops
from fontTools.ttLib import TTFont

VERSION = "1.1.1"
REGIONS = {
    "program": (.347, .016, .653, .056), "chapter": (.144, .056, .856, .118),
    "line1": (.208, .116, .793, .204), "line2": (.208, .203, .793, .293),
    "episode": (.864, .038, .961, .135), "title": (.242, .902, .758, .986),
    "frame": (.006, .022, .994, .974),
}
HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U000323af]{7}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")


def digest(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def required_text(obj, key):
    v = obj.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"missing/nontext {key}")
    return v


def exact_file(root, path, expected):
    p = (root / path).resolve()
    if not p.is_file() or not HEX.fullmatch(expected) or digest(p) != expected:
        raise ValueError(f"missing file or SHA256 mismatch: {path}")
    return p


def load_spec(path, script=None):
    path = Path(path).resolve()
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("spec must be an object")
    for key in ["episode_id", "version", "chapter", "title", "program", "story_ref",
                "main_action", "reference_ref", "asset_rights_ref", "source_relation_ref"]:
        required_text(obj, key)
    if not re.fullmatch(r"\d{2}-\d{2}", obj["episode_id"]) or obj["episode_id"][-2:] == "00":
        raise ValueError("episode_id must be NN-NN, episode nonzero")
    if obj["program"] != "脚滑的小子":
        raise ValueError("program name mismatch")
    lines = obj.get("couplet")
    if not isinstance(lines, list) or len(lines) != 2 or not all(
            isinstance(x, str) and HAN.fullmatch(x) for x in lines):
        raise ValueError("couplet must contain exactly two lines, seven Han characters each")
    if script:
        original = json.loads(Path(script).read_text(encoding="utf-8"))
        for key in ("episode_id", "title", "couplet"):
            if obj[key] != original[key]:
                raise ValueError("script mismatch: " + key)
    for key in ("chapter", "title"):
        if any(not c.isprintable() for c in obj[key]):
            raise ValueError("control character in " + key)
    font = obj.get("font", {})
    if not isinstance(font, dict):
        raise ValueError("font metadata absent")
    for key in ["path", "sha256", "family", "weight", "version", "source_url",
                "license_path", "license_sha256", "license_name", "rights_ref"]:
        required_text(font, key)
    if font.get("commercial_use_confirmed") is not True or font.get("open_source_confirmed") is not True:
        raise ValueError("font free/open/commercial-use confirmation absent")
    i = font.get("face_index", 0)
    if not isinstance(i, int) or isinstance(i, bool) or i < 0:
        raise ValueError("invalid font face_index")
    fp = exact_file(path.parent, font["path"], font["sha256"])
    lp = exact_file(path.parent, font["license_path"], font["license_sha256"])
    if lp.stat().st_size == 0:
        raise ValueError("empty license file")
    t = TTFont(fp, fontNumber=i, lazy=True)
    try:
        cmap = t.getBestCmap() or {}
        label = obj["program"] + obj["chapter"] + obj["title"] + "".join(lines) + obj["episode_id"][-2:]
        missing = sorted({c for c in label if not c.isspace() and ord(c) not in cmap})
        if missing:
            raise ValueError("missing glyph(s): " + "".join(missing))
    finally:
        t.close()
    return obj, fp, i


def square_png(path, minimum=160):
    path = Path(path)
    with Image.open(path) as im:
        if im.format != "PNG" or im.width != im.height or im.width < minimum:
            raise ValueError(f"must be square PNG >= {minimum}px: {path}")
        if getattr(im, "n_frames", 1) != 1:
            raise ValueError(f"animated source not supported: {path}")
        im.load()
        result = im.convert("RGBA")
        if result.getchannel("A").getextrema() != (255, 255):
            raise ValueError(f"source must have an opaque canvas: {path}")
        return result


def box(n, name):
    return tuple(round(x*n) for x in REGIONS[name])


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def fit_and_draw(layer, label, area, fp, face, *, padding=.05,
                 max_height=None, fixed_size=None, tracking=False, color=(233,198,121,255)):
    """Draw exact ink within area and return actual measured bounding box."""
    x0,y0,x1,y1 = area
    inset_x = max(1, round((x1-x0)*padding))
    inset_y = max(1, round((y1-y0)*padding))
    max_w, max_h = x1-x0-2*inset_x, y1-y0-2*inset_y
    if max_height is not None:
        max_h = min(max_h, max_height)
    if min(max_w, max_h) < 1:
        raise ValueError(f"empty text area: {label}")
    # No fallback font or stretch: test actual glyph ink.
    sizes = [fixed_size] if fixed_size else range(max_h*2, 0, -1)
    for size in sizes:
        font = ImageFont.truetype(str(fp), size=int(size), index=face, layout_engine=ImageFont.Layout.BASIC)
        b = font.getbbox(label)
        w,h = b[2]-b[0],b[3]-b[1]
        if 0 < w <= max_w and 0 < h <= max_h:
            # Reserve even side bearings and distribute only spare width between Han glyphs.
            gap = 0
            if tracking and re.fullmatch(r"[\u3400-\u9fff]{2,}", label):
                gap = min(round(size*.18), (max_w-w)//(len(label)-1))
                w += gap*(len(label)-1)
            x = round((x0+x1-w)/2)-b[0]
            y = round((y0+y1-h)/2)-b[1]
            draw = ImageDraw.Draw(layer)
            if gap:
                for i,c in enumerate(label):
                    offset=round(font.getlength(label[:i]))+i*gap
                    draw.text((x+offset,y),c,font=font,fill=color)
            else:
                draw.text((x,y),label,font=font,fill=color)
            ink = (x+b[0],y+b[1],x+b[0]+w,y+b[3])
            return {"font_px":size,"tracking_px":gap,"ink_box":list(ink),"ink_height_at_160":round(h*160/layer.width,2)}
    raise ValueError(f"text cannot fit selected region: {label}")


def ornaments(draw, n, gold, line):
    """Mirror the corner key pattern, side wisps and chapter scrolls."""
    def stroke(x, y, dx, dy, points):
        draw.line([(round(n*(x+dx*u)/1000), round(n*(y+dy*v)/1000))
                   for u,v in points], fill=gold, width=line, joint="curve")

    for dx in (1, -1):
        edge = 6 if dx == 1 else 994
        for y, dy in ((22, 1), (974, -1)):
            stroke(edge, y, dx, dy, [(0,44),(10,44),(10,10),(44,10),(44,0)])
            stroke(edge, y, dx, dy, [(0,28),(23,28),(23,18),(18,18),(18,23)])
            stroke(edge, y, dx, dy, [(28,0),(28,23),(18,23)])
        stroke(edge, 504, dx, 1, [(0,-60),(6,-37),(6,-20),(15,-9),(17,0),
               (14,7),(8,8),(6,4),(9,0),(12,2)])
        stroke(edge, 504, dx, 1, [(0,60),(7,38),(7,26),(22,12),(25,4),(24,-2)])
        x = 144 if dx == 1 else 856
        stroke(x, 88, dx, 1, [(5,13),(28,13),(36,6),(40,-5),(36,-12),(28,-15),
               (21,-12),(19,-6),(22,0),(29,0),(31,-5),(28,-7)])
        stroke(x, 88, dx, 1, [(40,-5),(47,-8),(54,-5),(57,3),(53,8),(45,8),
               (42,12),(71,12)])


def text_layer(base, spec, fp, face):
    n=base.width
    layer=Image.new("RGBA",base.size,(0,0,0,0))
    d=ImageDraw.Draw(layer)
    gold=(213,168,85,255); dark=(22,20,23,238); line=max(1,round(n*.0016))
    d.rectangle(box(n,"frame"),outline=gold,width=line)
    for k in ("program","chapter","title"):
        d.rounded_rectangle(box(n,k), radius=max(1,round(n*.005)),
                            fill=(79,30,25,250) if k=="title" else dark,outline=gold,width=line)
    d.ellipse(box(n,"episode"),fill=(83,35,29,249),outline=gold,width=line)
    ornaments(d,n,gold,line)
    metrics={}
    metrics["title"]=fit_and_draw(layer,spec["title"],box(n,"title"),fp,face,
                                  padding=.08, tracking=True, color=(255,231,162,255))
    for k,label in [("program",spec["program"]),("chapter",spec["chapter"]),
                    ("episode",spec["episode_id"][-2:])]:
        metrics[k]=fit_and_draw(layer,label,box(n,k),fp,face,
                                padding=.115 if k=="chapter" else .09)
    # Keep paired rosettes outside the measured title, even on thin plaques.
    left,_,right,_=metrics["title"]["ink_box"]
    a,b,c,dn=box(n,"title")
    if min(left-a,c-right) > n*.055:
        cy=(b+dn)//2
        r=max(2,round(n*.009))
        for cx in ((a+left)//2,(c+right)//2):
            d.polygon([(cx-r,cy),(cx,cy-r),(cx+r,cy),(cx,cy+r)],fill=gold)
            d.line((cx-2*r,cy,cx+2*r,cy),fill=gold,width=line)
    # Bound verse ink, never shrink it to compensate for an overlong title.
    dummy=Image.new("RGBA",base.size)
    line_sizes=[fit_and_draw(dummy,label,box(n,f"line{i}"),fp,face,
                             max_height=round(n*.052))["font_px"]
                for i,label in enumerate(spec["couplet"],1)]
    for i,label in enumerate(spec["couplet"],1):
        metrics[f"line{i}"]=fit_and_draw(layer,label,box(n,f"line{i}"),fp,face,
                                          fixed_size=min(line_sizes),color=(222,193,139,255))
    return layer,metrics


def assess_layout(spec, metrics, overlay):
    n=overlay.width
    for key in ("title","episode","program","chapter","line1","line2"):
        x0,y0,x1,y1=box(n,key)
        a,b,c,d=metrics[key]["ink_box"]
        if not (x0 <= a < c <= x1 and y0 <= b < d <= y1):
            raise ValueError("ink outside region: "+key)
    title=metrics["title"]["ink_height_at_160"]
    risks=[]
    if title <= 10:
        risks.append("title: inspect small lettering at 160px")
    if title <= max(metrics[key]["ink_height_at_160"] for key in ("line1","line2","chapter")):
        risks.append("title: compare hierarchy with couplet and chapter")
    for name, rect in spec.get("focus_boxes",{}).items():
        if (not isinstance(rect,list) or len(rect)!=4 or
                not all(type(x) in (int,float) for x in rect) or
                not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1)):
            raise ValueError("invalid focus box: "+name)
        region=tuple(round(n*v) for v in rect)
        if overlay.getchannel("A").crop(region).getbbox():
            risks.append(f"{name}: inspect overlay contact at {region}")
    return risks


def png_thumb(path, target):
    src=square_png(path)
    src.convert("RGB").resize((160,160),Image.Resampling.LANCZOS).save(target)


def record_file(path):
    return {"bytes":path.stat().st_size,"sha256":digest(path)}


def clean_spec(spec):
    # Avoid copying absolute paths, font bytes, or raw sensitive material.
    result = dict(spec)
    result["font"] = {k:v for k,v in spec["font"].items() if k not in ("path","license_path")}
    return result


def finish(tmp, spec, mode, metrics=None, risks=None):
    png_thumb(tmp/"original.png",tmp/"titled-160.png")
    png_thumb(tmp/"masked-source.png",tmp/"masked-160.png")
    n=square_png(tmp/"original.png").width
    payload={"schema":1,"tool_version":VERSION,"mode":mode,
             "episode_id":spec["episode_id"],"artifact_version":spec["version"],
             "geometry":{"width":n,"height":n,"thumb_width":160,"thumb_height":160,
                         "thumb_algorithm":"Pillow Lanczos RGB"},
             "spec":clean_spec(spec),"layout":metrics,"review_flags":risks,
             "status":{"mechanical":"exported","visual":"UNREVIEWED",
                       "adoption":"NOT_DECIDED","publication":"NOT_AUTHORIZED",
                       "font_license":"supplied_evidence_hash_checked_not_legal_determination",
                       "image_generation":"NOT_PERFORMED",
                       "same_source":"composited_from_masked_source" if mode=="render"
                           else "SUPPLIED_RELATION_UNVERIFIED"},
             "files":{p.name:record_file(p) for p in sorted(tmp.iterdir()) if p.is_file()}}
    write_json(tmp/"manifest.json",payload)
    return payload


def output_new(dest, action):
    dest=Path(dest).resolve()
    if dest.exists():
        raise ValueError(f"output already exists (use a new version): {dest}")
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(dir=dest.parent,prefix=".cover-staging-"))
    try:
        result=action(tmp)
        if dest.exists():
            raise ValueError(f"output appeared during export: {dest}")
        # Rename only when destination does not exist; caller uses unique version name.
        tmp.rename(dest)
        return result
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)  # created by this invocation, never a supplied directory.


def render(a):
    spec,fp,face=load_spec(a.spec, a.script)
    base=square_png(a.base,minimum=320)
    layer,metrics=text_layer(base,spec,fp,face)
    risks=assess_layout(spec,metrics,layer)
    def work(tmp):
        shutil.copyfile(a.base,tmp/"masked-source.png")
        layer.save(tmp/"layout-overlay.png")
        Image.alpha_composite(base,layer).convert("RGB").save(tmp/"original.png")
        guides=Image.new("RGBA",base.size,(0,0,0,0))
        g=ImageDraw.Draw(guides)
        for k in REGIONS:
            g.rectangle(box(base.width,k),outline=(255,0,255,210),width=max(1,round(base.width*.002)))
        guides.save(tmp/"layout-guides.png")
        write_json(tmp/"layout.json",{"regions_fraction":REGIONS,"measurements_px":metrics,
                   "warning":"plain local typesetting; inspect actual 160px and high-res"})
        return finish(tmp,spec,"render",metrics,risks)
    return output_new(a.out,work)


def export(a):
    spec,fp,face=load_spec(a.spec, a.script)
    original=square_png(a.original,minimum=320)
    masked=square_png(a.masked,minimum=320)
    if masked.size != original.size:
        raise ValueError("original and mask must have identical canvas dimensions")
    source=Path(a.source)
    if not source.is_file() or not source.stat().st_size or source.name in ("","manifest.json"):
        raise ValueError("readable editable source required")
    def work(tmp):
        shutil.copyfile(a.original,tmp/"original.png")
        shutil.copyfile(a.masked,tmp/"masked-source.png")
        shutil.copyfile(source,tmp/("editable-source"+source.suffix.lower()))
        return finish(tmp,spec,"export")
    return output_new(a.out,work)


def verify(a):
    root=Path(a.package).resolve()
    manifest=root/"manifest.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing or redirected manifest")
    m=json.loads(manifest.read_text(encoding="utf-8"))
    files=m["files"]
    required={"original.png","masked-source.png","titled-160.png","masked-160.png"}
    if m["mode"]=="render":
        required.update({"layout-overlay.png","layout-guides.png","layout.json"})
        relation="composited_from_masked_source"
    elif m["mode"]=="export":
        sources=[f for f in files if f=="editable-source" or f.startswith("editable-source.")]
        if len(sources)!=1 or not files[sources[0]]["bytes"]:
            raise ValueError("one non-empty editable-source required")
        required.add(sources[0])
        relation="SUPPLIED_RELATION_UNVERIFIED"
    else:
        raise ValueError("unknown cover mode")
    if set(files)!=required or {p.name for p in root.iterdir()}!=required|{"manifest.json"}:
        raise ValueError("package and manifest must list all required files exactly")
    if any(m["status"][key]!=value for key,value in (
            ("visual","UNREVIEWED"),("adoption","NOT_DECIDED"),("publication","NOT_AUTHORIZED"))):
        raise ValueError("candidate review status mismatch")
    if (m["schema"]!=1 or m["episode_id"]!=m["spec"]["episode_id"]
            or m["artifact_version"]!=m["spec"]["version"] or m["status"]["same_source"]!=relation):
        raise ValueError("manifest metadata mismatch")
    if a.script and not a.spec:
        raise ValueError("--script requires --spec")
    if a.spec:
        spec,fp,face=load_spec(a.spec,a.script)
        if clean_spec(spec)!=m["spec"]:
            raise ValueError("source brief mismatch")
    for name,expected in files.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or record_file(p)!=expected:
            raise ValueError("hash or size mismatch: "+name)
    orig=square_png(root/"original.png",minimum=320)
    mask=square_png(root/"masked-source.png",minimum=320)
    if (m["geometry"]["thumb_width"],m["geometry"]["thumb_height"]) != (160,160):
        raise ValueError("thumbnail dimension mismatch")
    if orig.size != mask.size or (orig.width,orig.height) != (m["geometry"]["width"],m["geometry"]["height"]):
        raise ValueError("high-res dimension mismatch")
    for f,src in [("titled-160.png",orig),("masked-160.png",mask)]:
        small=square_png(root/f)
        expected=src.convert("RGB").resize((160,160),Image.Resampling.LANCZOS)
        if small.size!=(160,160) or ImageChops.difference(small.convert("RGB"),expected).getbbox():
            raise ValueError("thumbnail pixel mismatch: "+f)
    risks=None
    if m["mode"]=="render":
        with Image.open(root/"layout-overlay.png") as img:
            overlay=img.convert("RGBA")
        if overlay.size != orig.size or ImageChops.difference(
                Image.alpha_composite(mask,overlay).convert("RGB"),orig.convert("RGB")).getbbox():
            raise ValueError("render composite pixel mismatch")
        if m["tool_version"]!=VERSION:
            raise ValueError("use the pinned rendering version for this package")
        risks=assess_layout(m["spec"],m["layout"],overlay)
        layout=json.loads((root/"layout.json").read_text(encoding="utf-8"))
        if (layout["measurements_px"]!=m["layout"] or risks!=m["review_flags"]
                or layout["regions_fraction"]!={k:list(v) for k,v in REGIONS.items()}):
            raise ValueError("layout metadata mismatch")
        if a.spec:
            expected,metrics=text_layer(mask,spec,fp,face)
            if metrics!=m["layout"] or expected.tobytes()!=overlay.tobytes():
                raise ValueError("render mismatch: check brief, font and rendering environment")
    return {"script_checked":bool(a.script),"review_flags":risks,"rerender_checked":bool(a.spec and m["mode"]=="render"),
            "mechanical":"PASS","files_checked":len(files),"visual":"UNREVIEWED",
            "adoption":"NOT_DECIDED","publication":"NOT_AUTHORIZED",
            "same_source":m["status"]["same_source"]}


def art_asset(a):
    brief=Path(a.spec)
    card=json.loads(brief.read_text(encoding="utf-8"))
    illustration = a.command.startswith("illustration")
    fields = ("version", "usage", "rights", "evidence", "required", "forbidden", "delta")
    fields += ("episode_id", "main_action") if illustration else ("identity", "stage")
    record={k:required_text(card,k) for k in fields}
    if illustration:
        if not re.fullmatch(r"[0-9]{2}-[0-9]{2}", record["episode_id"]) or record["episode_id"].endswith("-00"):
            raise ValueError("invalid illustration episode")
        record["kind"] = "illustration"
    image=exact_file(brief.parent,card["art"]["path"],card["art"]["sha256"])
    with Image.open(image) as im:
        if im.format!="PNG" or getattr(im,"n_frames",1)!=1:
            raise ValueError("art must be a single-frame PNG")
        im.load()
    record["art"]={"path":"art.png",**record_file(image)}
    if a.command in ("character","illustration"):
        def work(tmp):
            shutil.copyfile(image,tmp/"art.png")
            write_json(tmp/"source.json",record)
            return record
        return output_new(a.out,work)
    root=Path(a.package)
    if (root.is_symlink() or {p.name for p in root.iterdir()}!={"art.png","source.json"}
            or any(p.is_symlink() or not p.is_file() for p in root.iterdir())
            or record_file(root/"art.png")!=record_file(image)
            or json.loads((root/"source.json").read_text(encoding="utf-8"))!=record):
        raise ValueError("source card or art mismatch")
    return {"mechanical":"PASS","visual":"UNREVIEWED","art":record["art"]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest="command",required=True)
    pp=subs.add_parser("preflight")
    pp.add_argument("--spec",required=True)
    for mode in ("render","export"):
        sp=subs.add_parser(mode)
        sp.add_argument("--spec",required=True)
        sp.add_argument("--out",required=True)
        if mode=="render": sp.add_argument("--base",required=True)
        else:
            for arg in ("original","masked","source"):
                sp.add_argument("--"+arg,required=True)
    vp=subs.add_parser("verify")
    vp.add_argument("--package",required=True)
    vp.add_argument("--spec",help="cross-check against the independently obtained original brief")
    for name in ("preflight","render","export","verify"):
        subs.choices[name].add_argument("--script",help="independent selected turns.json")
    asset_modes=("character", "character-check", "illustration", "illustration-check")
    for cmd in asset_modes:
        cp=subs.add_parser(cmd)
        cp.add_argument("--spec",required=True)
        cp.add_argument("--out" if not cmd.endswith("-check") else "--package",required=True)
    a=p.parse_args()
    try:
        if a.command=="preflight":
            spec,_,_=load_spec(a.spec, a.script)
            result={"mechanical":"PASS","episode_id":spec["episode_id"],
                    "artifact_version":spec["version"],"font_glyphs":"covered",
                    "font_license":"supplied_evidence_hash_checked_not_legal_determination",
                    "visual":"UNREVIEWED"}
        elif a.command in asset_modes:
            result=art_asset(a)
        else:
            result=globals()[a.command](a)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
        print(json.dumps({"mechanical":"FAIL","error":str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    except Exception as exc:
        print(json.dumps({"mechanical":"FAIL","error":type(exc).__name__+": "+str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())
