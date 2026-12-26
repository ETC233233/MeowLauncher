"""Diagnostic A/B: add exactly this build's compiled application XBFs to its disposable publish output.
No source rework, fabricated pixels, downloaded resource files or mutations to shipping package.
"""
import hashlib
import json
import os
from pathlib import Path
import sys


def stage(project, output):
    obj=project/"obj"/"x64"/"Debug"/"net8.0-windows10.0.19041.0"/"win-x64"
    generated=list(obj.rglob("*.xbf")) if obj.is_dir() else []
    expected=sorted(p.relative_to(project).with_suffix(".xbf") for p in project.rglob("*.xaml")
                    if not any(part in {"bin","obj"} for part in p.relative_to(project).parts))
    info={"diagnostic_only":True,"compiled_from":"same exact candidate's dotnet publish",
          "files":[],"missing":[]}
    for rel in expected:
        matches=[p for p in generated if len(p.parts)>=len(rel.parts)
                 and tuple(x.lower() for x in p.parts[-len(rel.parts):])==tuple(x.lower() for x in rel.parts)]
        if not matches:
            info["missing"].append(rel.as_posix())
            continue
        choices=[(p,hashlib.sha256(p.read_bytes()).hexdigest()) for p in matches]
        if len({digest for _,digest in choices})!=1:
            raise ValueError("Ambiguous compiled XBF: "+rel.as_posix())
        p,digest=choices[0]
        target=output/rel
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
            raise ValueError("Refusing to overwrite differing resource: "+rel.as_posix())
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(p.read_bytes())
        info["files"].append(dict(path=rel.as_posix(),sha256=digest))
    return info


if __name__=="__main__":
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        raise SystemExit("Only the disposable hosted CI candidate can be modified")
    project,output,report=map(Path,sys.argv[1:])
    root=Path(os.environ["RUNNER_TEMP"]).resolve()
    if not output.resolve().is_relative_to(root) or not report.resolve().is_relative_to(root):
        raise SystemExit("Diagnostic layout must remain in runner temp")
    result=stage(project,output)
    report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(result,ensure_ascii=False),flush=True)
    if not result["files"]:
        raise SystemExit("No compiled XBFs found; diagnostic layout was not created")
