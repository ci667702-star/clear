"""다운로드 폴더 청소기.

파일을 종류별 폴더로 옮기고, 내용이 똑같은 파일은 '중복' 폴더에 모읍니다.
아무것도 삭제하지 않고, 마지막 정리는 되돌릴 수 있습니다.

  run.bat                       창으로 실행 (cleaner_gui.py)
  python cleaner.py             글자 메뉴로 실행
  python cleaner.py --preview   미리보기만
  python cleaner.py --undo      마지막 정리 되돌리기
  python cleaner.py --folder "D:\\아무폴더"   다른 폴더 정리
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from collections import defaultdict
from pathlib import Path

KINDS = {
    "사진": "jpg jpeg png gif webp bmp heic heif tif tiff svg ico avif raw",
    "영상": "mp4 mov mkv avi wmv webm m4v flv",
    "음악": "mp3 wav flac m4a aac ogg wma",
    "문서": "pdf doc docx hwp hwpx ppt pptx xls xlsx csv txt md rtf odt ods odp epub",
    "압축파일": "zip 7z rar tar gz tgz bz2 xz alz egg",
    "설치파일": "exe msi msix appx msixbundle appxbundle iso dmg apk",
    "코드": "py js ts jsx tsx java kt c cpp h cs go rs html css json xml yml yaml sql sh ps1 bat ipynb jar",
}
KIND_OF = {ext: kind for kind, exts in KINDS.items() for ext in exts.split()}
OTHER, DUP = "기타", "중복"
FOLDERS = [*KINDS, OTHER]
UNFINISHED = {".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload"}
LOG_DIR = ".청소기록"
COPY_MARK = re.compile(r"( \(\d+\)| - (복사본|Copy)( \(\d+\))?)$")
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # 열면 내려받기가 시작되는 OneDrive 파일


def downloads_folder():
    """다운로드 폴더를 다른 드라이브로 옮긴 경우도 찾는다."""
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            value, _ = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")
        return Path(os.path.expandvars(value))
    except (ImportError, OSError):
        return Path.home() / "Downloads"


def folder_problem(folder):
    """정리하면 안 되는 폴더면 이유를, 괜찮으면 None을 돌려준다."""
    if not folder.is_dir():
        return f"폴더를 찾을 수 없어요: {folder}"
    if folder == Path(folder.anchor) or folder == Path.home().resolve():
        return "드라이브 전체나 사용자 폴더는 정리하지 않아요. 안쪽 폴더를 골라 주세요."
    return None


def has_history(folder):
    return any((folder / LOG_DIR).glob("*.jsonl"))


def files_in(folder):
    """폴더 바로 아래의 일반 파일만. 숨김 파일, 링크, 받는 중인 파일은 제외."""
    found = []
    with os.scandir(folder) as entries:
        for e in entries:
            if e.is_symlink() or not e.is_file(follow_symlinks=False):
                continue
            info = e.stat(follow_symlinks=False)
            attrs = getattr(info, "st_file_attributes", 0)
            if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM) or e.name.startswith("."):
                continue
            path = Path(e.path)
            if path.suffix.lower() in UNFINISHED:
                continue
            found.append((path, info.st_size, info.st_mtime, bool(attrs & CLOUD_ONLY)))
    return found


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.digest()


def find_duplicates(new, old):
    """{중복 파일: 남길 원본}. 이미 정리된 파일이 있으면 그쪽을 원본으로 본다."""
    by_size = defaultdict(list)
    for is_new, group in ((False, old), (True, new)):
        for path, size, mtime, cloud in group:
            if size and not cloud:
                by_size[size].append((is_new, bool(COPY_MARK.search(path.stem)), mtime, path))
    result = {}
    for group in by_size.values():
        if len(group) < 2 or not any(g[0] for g in group):
            continue
        same = defaultdict(list)
        for item in group:
            try:
                same[digest(item[3])].append(item)
            except OSError:
                pass  # 다른 프로그램이 쓰는 중이면 중복 검사에서 뺀다
        for items in same.values():
            items.sort(key=lambda i: (i[0], i[1], i[2], i[3].name))
            for item in items[1:]:
                if item[0]:
                    result[item[3]] = items[0][3]
    return result


def make_plan(folder):
    new = files_in(folder)
    old = [f for name in FOLDERS if (folder / name).is_dir() for f in files_in(folder / name)]
    dups = find_duplicates(new, old)
    taken, plan = set(), []
    for path, size, _, _ in sorted(new):
        kind = DUP if path in dups else KIND_OF.get(path.suffix.lower().lstrip("."), OTHER)
        target, n = folder / kind / path.name, 1
        while str(target).lower() in taken or target.exists():
            target = folder / kind / f"{path.stem} [{n}]{path.suffix}"
            n += 1
        taken.add(str(target).lower())
        plan.append((path, target, size, dups.get(path)))
    return plan


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024


def show(plan):
    groups = defaultdict(list)
    for item in plan:
        groups[item[1].parent.name].append(item)
    for kind in [*FOLDERS, DUP]:
        items = groups.get(kind)
        if not items:
            continue
        print(f"\n[{kind}] {len(items)}개, {human(sum(i[2] for i in items))}")
        limit = 20 if kind == DUP else 5
        for path, _, _, original in items[:limit]:
            print(f"   {path.name}" + (f"  (원본: {original.name})" if original else ""))
        if len(items) > limit:
            print(f"   ... 외 {len(items) - limit}개")


def run(folder, plan):
    logs = folder / LOG_DIR
    logs.mkdir(exist_ok=True)
    log = logs / f"{time.time_ns()}.jsonl"
    done, failed = 0, []
    with open(log, "w", encoding="utf-8") as f:
        for src, dst, _, _ in plan:
            try:
                dst.parent.mkdir(exist_ok=True)
                if dst.exists():
                    raise FileExistsError("같은 이름의 파일이 이미 있음")
                # 옮기기 전에 적어둬야 중간에 꺼져도 되돌릴 수 있다
                f.write(json.dumps([src.name, f"{dst.parent.name}/{dst.name}"], ensure_ascii=False) + "\n")
                f.flush()
                os.rename(src, dst)
                done += 1
            except OSError as e:
                failed.append((src.name, e.strerror or str(e)))
    if not done:
        log.unlink()
    return done, failed


def undo(folder):
    logs = sorted((folder / LOG_DIR).glob("*.jsonl")) if (folder / LOG_DIR).is_dir() else []
    if not logs:
        return None
    back, failed, left = 0, [], []
    for line in logs[-1].read_text(encoding="utf-8").splitlines():
        try:
            name, moved = json.loads(line)
        except ValueError:
            continue
        src, dst = folder / name, folder / moved
        if not dst.exists():
            continue  # 옮기지 못했거나, 정리 뒤에 직접 옮기거나 지운 파일
        try:
            if src.exists():
                raise FileExistsError("원래 자리에 같은 이름의 파일이 있음")
            os.rename(dst, src)
            back += 1
        except OSError as e:
            failed.append((name, e.strerror or str(e)))
            left.append(line)
    if left:
        logs[-1].write_text("\n".join(left) + "\n", encoding="utf-8")
    else:
        logs[-1].unlink()
    for name in [*FOLDERS, DUP, LOG_DIR]:
        try:
            (folder / name).rmdir()  # 비어 있을 때만 지워진다
        except OSError:
            pass
    return back, failed


def report(failed):
    if failed:
        print(f"{len(failed)}개는 옮기지 못하고 그대로 뒀어요:")
        for name, why in failed:
            print(f"   {name} ({why})")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="다운로드 폴더 청소기")
    ap.add_argument("--folder", type=Path, help="정리할 폴더 (기본: 다운로드)")
    ap.add_argument("--preview", action="store_true", help="미리보기만")
    ap.add_argument("--undo", action="store_true", help="마지막 정리 되돌리기")
    ap.add_argument("--yes", action="store_true", help="묻지 않고 정리")
    a = ap.parse_args()

    folder = (a.folder or downloads_folder()).resolve()
    if problem := folder_problem(folder):
        sys.exit(problem)
    print(f"폴더: {folder}")

    if not (a.preview or a.undo or a.yes):
        print("\n1. 정리하기 (먼저 보여주고 물어봐요)\n2. 마지막 정리 되돌리기")
        choice = input("번호: ").strip()
        if choice not in ("1", "2"):
            return
        a.undo = choice == "2"
    if a.undo:
        result = undo(folder)
        if result is None:
            print("되돌릴 정리 기록이 없어요.")
        else:
            print(f"{result[0]}개를 원래 자리로 돌려놨어요.")
            report(result[1])
        return

    print("파일을 살펴보는 중이에요.")
    plan = make_plan(folder)
    if not plan:
        print("정리할 파일이 없어요.")
        return
    show(plan)
    if a.preview:
        return
    if not a.yes and input(f"\n{len(plan)}개를 옮길까요? (y/n): ").strip().lower() not in ("y", "yes", "ㅛ"):
        print("아무것도 옮기지 않았어요.")
        return
    done, failed = run(folder, plan)
    print(f"\n{done}개를 옮겼어요.")
    report(failed)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n그만뒀어요.")
