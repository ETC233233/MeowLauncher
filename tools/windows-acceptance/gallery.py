"""Stage verified, reviewed screenshots for a PR; never uploads, submits or modifies an existing file."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
from urllib.parse import quote
from routes import routes, public_beta_routes


def stage(folder, destination, commit, prefix):
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    if not re.fullmatch("[0-9a-f]{40}", commit) or report.get("commit") != commit:
        raise ValueError("Report and candidate commit differ")
    if report.get("diagnostic_only") or report.get("layout") not in (None,"publish"):
        raise ValueError("Diagnostic package layout is not application acceptance; do not stage for publication")
    allowed = {r[1] for r in (public_beta_routes() if report.get("channel")=="beta" else routes)}
    captured = [r for r in report["routes"] if r["status"] == "captured" and not r.get("review_only_feature")]
    if not captured:
        raise ValueError("No captured routes; do not make a gallery")
    entries = []
    for item in captured:
        slug = item["id"]
        if slug not in allowed or item["image"] != slug+".png":
            raise ValueError("Invalid route/image")
        p = folder / item["image"]
        if p.is_symlink() or p.resolve().parent != folder.resolve():
            raise ValueError("Unsafe screenshot path")
        data = p.read_bytes()
        if (data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR"
                or struct.unpack(">II", data[16:24]) != (item["width"], item["height"])
                or hashlib.sha256(data).hexdigest() != item["sha256"]):
            raise ValueError("Image not identical to capture: " + slug)
        entries.append((slug,p))
    destination.mkdir(parents=True, exist_ok=False)
    lines = [f"Windows WinUI candidate: `{commit}`; run {report['run_id']}, attempt {report['run_attempt']}.",
             f"Verified screenshots: {len(entries)}/{len(report['routes'])} scripted states. Run status: {report['status']}.",
             "Uncaptured or gated states are not validated. Source inventory is not runtime evidence.", ""]
    for slug, file in entries:
        shutil.copyfile(file, destination / file.name)
        lines += [f"**{slug}**", f"![{slug}]({prefix.rstrip('/')}/{quote(file.name)})", ""]
    shutil.copyfile(folder/"report.json", destination/"report.json")
    return "\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("artifact", type=Path)
    p.add_argument("destination", type=Path, help="new directory; review every image before publishing")
    p.add_argument("--commit", required=True, help="expected FULL source commit used to build the launcher")
    p.add_argument("--image-prefix", required=True, help="PR-visible URL of the reviewed images directory")
    a=p.parse_args()
    print(stage(a.artifact,a.destination,a.commit,a.image_prefix))
