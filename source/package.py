"""Build the distributable macOS app, Finder action, and public sample."""
from pathlib import Path
import argparse
import plistlib
import shutil
import subprocess
import tempfile
import uuid

from companion import html, load

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--apps", type=Path, default=root/"build")
parser.add_argument("--dist", type=Path, default=root/"dist")
args = parser.parse_args()
out = args.apps.resolve()
contents = out / "Story Companion.app/Contents"
resources = contents / "Resources"
resources.mkdir(parents=True, exist_ok=True)
macos = contents / "MacOS"
macos.mkdir(exist_ok=True)


def plist(path, obj):
    path.write_bytes(plistlib.dumps(obj))


plist(contents / "Info.plist", {
    "CFBundleDisplayName":"Story Companion","CFBundleName":"Story Companion","CFBundleExecutable":"StoryCompanion",
    "CFBundleIdentifier":"org.storycompanion.reader","CFBundlePackageType":"APPL","CFBundleVersion":"2",
    "CFBundleShortVersionString":"1.1","LSMinimumSystemVersion":"12.0","NSHighResolutionCapable":True,
    "CFBundleDocumentTypes":[{"CFBundleTypeName":"PDF document","LSItemContentTypes":["com.adobe.pdf"],
                             "CFBundleTypeRole":"Viewer","LSHandlerRank":"Alternate"}]})
with tempfile.TemporaryDirectory() as tmp:
    helpers = contents / "Helpers"
    helpers.mkdir(exist_ok=True)
    for name, folder in (("StoryCompanion", macos), ("NotebookText", helpers)):
        bins = []
        for arch in ("arm64","x86_64"):
            binary = str(Path(tmp)/(name+"-"+arch))
            subprocess.run(["swiftc","-O","-target",arch+"-apple-macos12.0","-module-cache-path","/tmp/StoryCompanionModules",
                            str(root/(name+".swift")),"-o",binary],check=True)
            bins.append(binary)
        output = folder/name
        subprocess.run(["lipo","-create",*bins,"-output",str(output)],check=True)
        subprocess.run(["codesign","--force","--sign","-",str(output)],check=True)
for name in ("reader.html","companion.py","demo.json"):
    shutil.copy2(root/name, resources/name)
subprocess.run(["codesign","--force","--sign","-",str(contents.parent)],check=True)

action = out / "Build Story Companion.workflow/Contents"
action.mkdir(parents=True,exist_ok=True)
name = "Build Story Companion"
plist(action/"Info.plist", {"NSServices":[{"NSMenuItem":{"default":name},"NSMessage":"runWorkflowAsService",
    "NSSendFileTypes":["com.adobe.pdf"],"NSRequiredContext":{"NSApplicationIdentifier":"com.apple.finder"},
    "NSIconName":"NSActionTemplate"}]})
bundle = Path("/System/Library/Automator/Run Shell Script.action")
info=plistlib.loads((bundle/"Contents/Info.plist").read_bytes())
finder="/System/Library/CoreServices/Finder.app"
workflow=dict(applicationBundleID="com.apple.finder",applicationPath=finder,applicationPaths=[finder],
    applicationBundleIDsByPath={finder:"com.apple.finder"},serviceApplicationBundleID="com.apple.finder",
    serviceApplicationPath=finder,outputTypeIdentifier="com.apple.Automator.nothing",
    serviceOutputTypeIdentifier="com.apple.Automator.nothing",inputTypeIdentifier="com.apple.Automator.fileSystemObject",
    serviceInputTypeIdentifier="com.apple.Automator.fileSystemObject",presentationMode=15,
    processesInput=False,serviceProcessesInput=False,useAutomaticInputType=False,
    workflowTypeIdentifier="com.apple.Automator.servicesMenu",systemImageName="NSActionTemplate")
shell='/usr/bin/open -b org.storycompanion.reader "$@"'
params=dict(info["AMDefaultParameters"],COMMAND_STRING=shell,inputMethod=1,shell="/bin/sh")
step={"AMAccepts":info["AMAccepts"],"AMProvides":info["AMProvides"],"AMActionVersion":info["CFBundleShortVersionString"],
      "ActionBundlePath":str(bundle),"ActionName":"Run Shell Script","ActionParameters":params,
      "BundleIdentifier":"com.apple.RunShellScript","Class Name":"RunShellScriptAction","UUID":str(uuid.uuid4()),
      "InputUUID":str(uuid.uuid4()),"OutputUUID":str(uuid.uuid4()),"isViewVisible":True}
plist(action/"document.wflow",{"AMApplicationBuild":"523","AMApplicationVersion":"2.10","AMDocumentVersion":"2",
    "actions":[{"action":step,"isViewVisible":True}],"connectors":{},"workflowMetaData":workflow})
demo=html(load(root/"demo.json"))
(out/"Story-Companion-Demo.html").write_text(demo)
dist=args.dist.resolve()
dist.mkdir(parents=True,exist_ok=True)
(dist/"index.html").write_text(demo)
with tempfile.TemporaryDirectory() as tmp:
    kit=Path(tmp)/"Story Companion for Mac";kit.mkdir()
    public_app = kit / "Story Companion.app"
    for name in ("Info.plist", "MacOS/StoryCompanion", "Helpers/NotebookText",
                 "Resources/reader.html", "Resources/demo.json", "Resources/companion.py"):
        destination = public_app / "Contents" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(contents / name, destination)
    subprocess.run(["codesign", "--force", "--sign", "-", str(public_app)], check=True)
    for name in ("Info.plist", "document.wflow"):
        destination = kit / "Build Story Companion.workflow/Contents" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(action / name, destination)
    shutil.copy2(out/"Story-Companion-Demo.html", kit/"Story-Companion-Demo.html")
    shutil.copy2(root/"Read Me.txt",kit/"Read Me.txt")
    target = dist/"Story-Companion-Mac.zip"
    archive = Path(tmp)/target.name
    subprocess.run(["ditto","-c","-k","--keepParent","--norsrc","--noextattr",str(kit),str(archive)],check=True)
    shutil.copyfile(archive, target)
