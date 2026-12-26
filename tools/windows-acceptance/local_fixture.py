"""Clearly labelled disposable UI data. Not a real installed/running Minecraft game."""
import json
import os
from pathlib import Path
from zipfile import ZipFile

INSTANCE="1.20.1-CI-UI-Fixture"
NESTED="CI-Nested-Pack"
NESTED_HINT=("此实例包含嵌套的游戏目录，无法直接启动。请将包含该 .minecraft 的文件夹"
             "移至其他目录，再在实例管理中添加其中的 .minecraft 游戏目录。")
WORLD="CI-Fixture-World"
MOD="CI Fixture Mod"
PACK="CI-Fixture-Resource.zip"
SHADER="CI-Fixture-Shader.zip"
SHOT="CI-Fixture-Not-Gameplay.png"


def fixture_root(exe:Path):
    # Called only after the normal OOBE has chosen/saved a directory on a guarded
    # fresh hosted account. Never overwrite or import existing user data.
    prefs=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"app.json"
    p=json.loads(prefs.read_text(encoding="utf8"))
    if not p.get("Onboarded"):
        raise ValueError("Onboarding did not save successfully")
    appdata=Path(os.environ["APPDATA"])/"MeowLauncher"/".minecraft"
    candidate=exe.parent/".minecraft"
    selected=Path(p["McDir"]).resolve(strict=True)
    if selected not in {appdata.resolve(),candidate.resolve()}:
        raise ValueError("Unexpected game root; no test files written")
    root=selected/"versions"
    if root.is_symlink() or root.resolve().parent!=selected:
        raise ValueError("Linked fixture target")
    return root


def seed_nested(exe:Path):
    wrapper=fixture_root(exe)/NESTED
    wrapper.mkdir(exist_ok=False)
    # Plausible outer profile AND a nested .minecraft/versions tree. A valid
    # sibling already exists; the wrapper must remain visible, never selectable.
    (wrapper/(NESTED+".json")).write_text(json.dumps({"id":NESTED,"type":"release"}),encoding="utf8")
    inner=wrapper/".minecraft"/"versions"/"CI-Inner"
    inner.mkdir(parents=True)
    (inner/"CI-Inner.json").write_text('{"id":"CI-Inner"}',encoding="utf8")
    return {"outer":NESTED,"inner":"CI-Inner","meaning":"Nested-directory fixture, no game binaries."}


def seed(exe:Path):
    root=fixture_root(exe)
    v=root/INSTANCE
    v.mkdir(parents=True,exist_ok=False)
    metadata={"id":INSTANCE,"inheritsFrom":"1.20.1","clientVersion":"1.20.1","type":"release",
              "mainClass":"net.fabricmc.loader.impl.launch.knot.KnotClient",
              "libraries":[{"name":"net.fabricmc:fabric-loader:0.16.10"}]}
    (v/(INSTANCE+".json")).write_text(json.dumps(metadata),encoding="utf8")
    # These archives contain test metadata only, no game/client executables.
    (v/"mods").mkdir()
    mod_json={"schemaVersion":1,"id":"ci_fixture_mod","version":"1.0.0","name":MOD,
              "description":"Disposable UI fixture; no executable mod code","environment":"*"}
    for name in ("CI-Fixture-Mod.jar","CI-Fixture-Disabled.jar.disabled"):
        with ZipFile(v/"mods"/name,"x") as z:
            z.writestr("fabric.mod.json",json.dumps(mod_json if name.endswith(".jar") else dict(mod_json,name="CI Fixture Disabled Mod",id="ci_fixture_disabled")))
    (v/"resourcepacks").mkdir()
    with ZipFile(v/"resourcepacks"/PACK,"x") as z:
        z.writestr("pack.mcmeta",json.dumps({"pack":{"pack_format":15,"description":"CI UI resource-pack fixture (no game content)"}}))
    (v/"shaderpacks").mkdir()
    with ZipFile(v/"shaderpacks"/SHADER,"x") as z:
        z.writestr("shaders/README.txt","CI UI fixture only; not a functioning shader.")
    (v/"saves"/WORLD).mkdir(parents=True)
    (v/"saves"/WORLD/"README.txt").write_text("CI UI directory fixture, not a valid Minecraft world.",encoding="utf8")
    (v/"logs").mkdir()
    (v/"logs"/"latest.log").write_text("[12:00:00] [main/INFO]: CI UI fixture log, not a game run.\n"
                                       "[12:00:01] [main/WARN]: Fixture warning.\n"
                                       "[12:00:02] [main/ERROR]: Fixture error for log-level filtering.\n",encoding="utf8")
    (v/"screenshots").mkdir()
    from PIL import Image,ImageDraw
    im=Image.new("RGB",(420,240),(26,57,87))
    draw=ImageDraw.Draw(im)
    draw.text((24,90),"CI UI fixture only\nNOT A GAMEPLAY SCREENSHOT",fill=(255,255,255))
    im.save(v/"screenshots"/SHOT)
    return {"instance":INSTANCE,"contents":["mod metadata","pack metadata","shader directory stub","world directory stub","synthetic test log","labelled non-game preview"],
            "meaning":"Disposable local UI fixture; no executable client, genuine gameplay, save or live install claimed."}
