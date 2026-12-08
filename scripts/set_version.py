"""Đổi số phiên bản: python scripts/set_version.py 1.0.2 "Ghi chú thay đổi"
Chỉ sửa dòng CURRENT_VERSION trong omp/version.py (giữ nguyên các dòng khác) và chèn ghi chú lên đầu changelog.txt.
Sau đó: git commit, rồi git tag v1.0.2 && git push --tags (CI kiểm tra tag phải khớp CURRENT_VERSION)."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    if len(sys.argv) < 2 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
        sys.exit('Dùng: python scripts/set_version.py X.Y.Z ["ghi chú"]')
    ver, note = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    vf = ROOT / "omp" / "version.py"
    text = vf.read_text(encoding="utf-8")
    new, n = re.subn(r'^(CURRENT_VERSION\s*=\s*)(["\']).*?\2', lambda m: f'{m.group(1)}"{ver}"', text, flags=re.M)
    if n != 1:
        sys.exit("Không tìm thấy đúng 1 dòng CURRENT_VERSION trong omp/version.py")
    vf.write_text(new, encoding="utf-8", newline="\n")
    if note:
        cf = ROOT / "changelog.txt"
        old = cf.read_text(encoding="utf-8") if cf.exists() else ""
        cf.write_text(f"v{ver}: {note}\n" + old, encoding="utf-8", newline="\n")
    print(f"OK: CURRENT_VERSION = {ver}")


if __name__ == "__main__":
    main()
