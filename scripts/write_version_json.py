"""CI: ghi version.json SAU KHI Release đã publish. Dùng: python scripts/write_version_json.py X.Y.Z dist/OutboundMasterPicking.exe changelog.txt"""
import hashlib, json, os, sys

version, exe, changelog = sys.argv[1:4]
repo = os.environ["GITHUB_REPOSITORY"]
with open(exe, "rb") as f:
    sha = hashlib.sha256(f.read()).hexdigest()
with open(changelog, encoding="utf-8") as f:
    notes = f.read().strip()
data = {"version": version,
        "download_url": f"https://github.com/{repo}/releases/download/v{version}/OutboundMasterPicking.exe",
        "sha256": sha,
        "changelog": notes}
with open("version.json", "w", encoding="utf-8", newline="\n") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")
# Không print() nội dung tiếng Việt: console Windows cp1252 sẽ UnicodeEncodeError
print(f"OK: version.json -> {version}, sha256={sha[:12]}...")
