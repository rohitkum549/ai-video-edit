"""Create a new trip or inventory the raw inputs without modifying them."""
from pathlib import Path
import argparse, re, subprocess, json, shutil
from datetime import datetime
root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("command", choices=["new","scan"])
parser.add_argument("name")
args = parser.parse_args()
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.name):
    parser.error("Use letters, numbers, underscore or dash")
p = root/"projects"/args.name
if args.command == "new":
    if p.exists():
        parser.error("Project already exists")
    for folder in ("raw/videos","raw/photos","raw/voice","work","exports","assets/music"):
        (p/folder).mkdir(parents=True)
    shutil.copyfile(root/"tools/template.md",p/"brief.md")
    (p/"cues.csv").write_text("clock,path,start,end,action,notes\n")
    print(p)
else:
    if not (p/"raw").is_dir() or not shutil.which("ffprobe"):
        parser.error("Check project name and ffprobe installation")
    rows = []
    for f in sorted((p/"raw").rglob("*")):
        if not f.is_file() or f.name.startswith(".") or not f.resolve().is_relative_to((p/"raw").resolve()):
            continue
        row = {"path":f.relative_to(p).as_posix(),"bytes":f.stat().st_size}
        try:
            proc = subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file","-show_entries",
                "format=duration:format_tags=creation_time:stream=codec_type,codec_name,width,height,avg_frame_rate,color_transfer:stream_side_data=rotation",
                "-of","json",str(f)],capture_output=True,text=True,errors="replace",timeout=60)
            if proc.returncode:
                row["warning"] = proc.stderr[:300] or "Check decoder"
            else:
                row.update(json.loads(proc.stdout))
        except (subprocess.TimeoutExpired,ValueError,OSError) as exc:
            row["warning"] = str(exc)
        rows.append(row)
    (p/"work").mkdir(exist_ok=True)
    out = p/"work"/datetime.now().strftime("inventory_%Y%m%d_%H%M%S_%f.json")
    out.write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding="utf8")
    print(len(rows),"files,",sum("warning" in r for r in rows),"warnings",out)
