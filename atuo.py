#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atuo 2 - 내 컴퓨터 정리 도구 (Windows / macOS / Linux, 파이썬 3.8 이상 · 표준 라이브러리만 사용)

  python atuo.py            메뉴로 실행
  python atuo.py scan       진단: 공간이 어디에 쓰였는지, 무엇을 지울 수 있는지 (아무것도 지우지 않음)
  python atuo.py clean      하나씩 물어보면서 정리
  python atuo.py analyze    폴더별 용량을 직접 들어가 보며 확인
  python atuo.py system     시스템 영역 정리 (Windows: 업데이트 찌꺼기, Windows.old, 최대 절전 파일 등)
  python atuo.py apps       안 쓰는 앱 정리
  python atuo.py memory     메모리(RAM)를 많이 쓰는 프로그램 보기
  python atuo.py restore    보관함에 있는 파일 되살리기
  python atuo.py empty      보관함 비우기 (이때 실제로 용량이 확보됨)

안전 원칙
  - 다시 만들어지는 것(임시파일, 캐시, 빌드 산출물)만 바로 삭제한다.
  - 사용자의 파일(큰 파일, 오래된 다운로드, 중복 파일, 해석 재시작 파일)은 반드시 물어보고,
    삭제 대신 '같은 드라이브'의 보관함으로 옮긴다. 30일 동안 restore 로 되살릴 수 있다.
  - Windows 시스템 영역은 직접 지우지 않고 Windows 에 들어 있는 도구(디스크 정리, DISM, powercfg)로 정리한다.
  - 시스템 폴더, 홈 폴더 자체, .ssh, 카카오톡 대화 데이터 같은 중요한 경로는 절대 건드리지 않는다.
"""
import argparse
import calendar
import codecs
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
import unicodedata
import uuid
from collections import defaultdict
from glob import escape as glob_escape, glob
from pathlib import Path

VERSION = "2.0.0"
SYSTEM = platform.system()  # Windows / Darwin / Linux
IS_WIN = SYSTEM == "Windows"
IS_MAC = SYSTEM == "Darwin"
if IS_WIN:
    import ctypes
    import winreg

DAY = 86400
MB = 1024 * 1024
GB = 1024 * MB
KEEP_DAYS = 30          # 보관함 보관 기간
SAGE_ID = 4242          # 디스크 정리(cleanmgr) 설정 번호
DATA_PREFIX = "/System/Volumes/Data"   # macOS 데이터 볼륨

# ───────────────────────── 기준 폴더 ─────────────────────────

HOME = DATA_DIR = TRASH_DIR = INDEX_FILE = LOG_FILE = REPORT_DIR = None
P = {}                 # 자주 쓰는 기준 폴더 (home, local, roaming, sysroot ...)
PROTECTED = set()      # 이 경로 '자체'는 절대 지우거나 옮기지 않음
GUARDED = []           # (폴더, 예외): 폴더 안은 예외로 적힌 곳 말고는 절대 건드리지 않음
SANDBOX = False
_USER_DIRS = None
_LAST_SCAN = None


def _env_dir(name, default):
    v = None if SANDBOX else os.environ.get(name)
    return Path(v) if v else Path(default)


def setup_paths(home=None, sandbox=False):
    """기준 폴더를 정한다. sandbox=True 면 모든 경로를 home 아래로 잡는다 (테스트용)."""
    global HOME, DATA_DIR, TRASH_DIR, INDEX_FILE, LOG_FILE, REPORT_DIR
    global P, PROTECTED, GUARDED, SANDBOX, _USER_DIRS, _LAST_SCAN
    SANDBOX = sandbox
    HOME = Path(home) if home else Path.home()
    DATA_DIR = HOME / ".atuo"
    TRASH_DIR = DATA_DIR / "trash"
    INDEX_FILE = TRASH_DIR / "index.json"
    LOG_FILE = DATA_DIR / "history.log"
    REPORT_DIR = DATA_DIR / "reports"
    _USER_DIRS = None
    _LAST_SCAN = None
    P = {"home": HOME}
    if IS_WIN:
        drive = HOME.parent / "_sys" if sandbox else Path((os.environ.get("SystemDrive") or "C:").rstrip("\\") + "\\")
        P["sysdrive"] = drive
        P["sysroot"] = _env_dir("SystemRoot", drive / "Windows")
        P["programdata"] = _env_dir("ProgramData", drive / "ProgramData")
        P["pf"] = _env_dir("ProgramW6432", _env_dir("ProgramFiles", drive / "Program Files"))
        P["pf86"] = _env_dir("ProgramFiles(x86)", drive / "Program Files (x86)")
        P["local"] = _env_dir("LOCALAPPDATA", HOME / "AppData" / "Local")
        P["roaming"] = _env_dir("APPDATA", HOME / "AppData" / "Roaming")
        P["locallow"] = HOME / "AppData" / "LocalLow"
        P["temp"] = _env_dir("TEMP", P["local"] / "Temp")
    else:
        P["cache"] = _env_dir("XDG_CACHE_HOME", HOME / ".cache")
        P["config"] = _env_dir("XDG_CONFIG_HOME", HOME / ".config")
        P["share"] = _env_dir("XDG_DATA_HOME", HOME / ".local" / "share")
        P["lib"] = HOME / "Library"
    PROTECTED = _protected_set()
    GUARDED = _guarded_trees()


def user_dirs():
    """바탕 화면·문서·다운로드 같은 사용자 폴더 (Windows 는 위치를 옮겼어도 찾아냄)."""
    global _USER_DIRS
    if _USER_DIRS is not None:
        return _USER_DIRS
    d = {"desktop": HOME / "Desktop", "documents": HOME / "Documents",
         "downloads": HOME / "Downloads", "pictures": HOME / "Pictures",
         "music": HOME / "Music", "videos": HOME / ("Movies" if IS_MAC else "Videos")}
    if IS_WIN and not SANDBOX:
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        names = {"desktop": "Desktop", "documents": "Personal", "pictures": "My Pictures",
                 "music": "My Music", "videos": "My Video",
                 "downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}
        for k, v in names.items():
            val = reg_get(winreg.HKEY_CURRENT_USER, key, v)
            if isinstance(val, str) and val.strip():
                d[k] = Path(os.path.expandvars(val))
    elif not IS_MAC and not SANDBOX:
        keys = {"XDG_DESKTOP_DIR": "desktop", "XDG_DOCUMENTS_DIR": "documents",
                "XDG_DOWNLOAD_DIR": "downloads", "XDG_PICTURES_DIR": "pictures",
                "XDG_MUSIC_DIR": "music", "XDG_VIDEOS_DIR": "videos"}
        try:
            for line in (P["config"] / "user-dirs.dirs").read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() in keys:
                    v = v.strip().strip('"').replace("$HOME", str(HOME))
                    if v and v.rstrip("/") != str(HOME):
                        d[keys[k.strip()]] = Path(v)
        except OSError:
            pass
    _USER_DIRS = d
    return d


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def _under(p, root):
    """정규화된 경로 p 가 root 자체이거나 그 안에 있으면 True."""
    return p == root or p.startswith(root.rstrip("\\/") + os.sep)


# ───────────────────────── 화면 출력 ─────────────────────────

_OUT = sys.stdout       # 진행 표시는 보고서 파일에 남기지 않도록 화면에 직접 쓴다
USE_COLOR = False
KO_KEYS = {"ㅛ": "y", "ㅜ": "n", "ㅁ": "a", "ㄴ": "s", "ㅂ": "q", "ㄱ": "r", "ㅐ": "o", "ㅕ": "u"}


def _isatty(stream=None):
    try:
        return (stream or sys.stdout).isatty()
    except (AttributeError, ValueError):
        return False


def _init_console():
    global USE_COLOR, _OUT
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if IS_WIN:
        os.system("")  # ANSI 색상 켜기
        try:  # 빈 카드 리더 등에서 '디스크가 없습니다' 창이 뜨지 않게
            ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)
        except Exception:
            pass
    _OUT = sys.stdout
    USE_COLOR = _isatty() and not os.environ.get("NO_COLOR")


def c(text, code):
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else str(text)


def bold(t): return c(t, "1")
def dim(t): return c(t, "2")
def green(t): return c(t, "32")
def yellow(t): return c(t, "33")
def red(t): return c(t, "31")
def cyan(t): return c(t, "36")


def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def ago(ts):
    if not ts:
        return "알 수 없음"
    d = int((time.time() - ts) / DAY)
    if d < 1:
        return "오늘"
    if d < 30:
        return f"{d}일 전"
    if d < 365:
        return f"{d // 30}개월 전"
    return f"{d // 365}년 전"


def _cw(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def dwidth(s):
    return sum(_cw(ch) for ch in s)


def clip_left(s, width):
    """앞을 잘라 width 칸에 맞춘다 (경로는 끝부분이 중요하다)."""
    if dwidth(s) <= width:
        return s
    out, w = [], 3
    for ch in reversed(s):
        w += _cw(ch)
        if w > width:
            break
        out.append(ch)
    return "..." + "".join(reversed(out))


def clip_right(s, width):
    if dwidth(s) <= width:
        return s
    out, w = [], 3
    for ch in s:
        w += _cw(ch)
        if w > width:
            break
        out.append(ch)
    return "".join(out) + "..."


def short(path, width=70):
    s = str(path)
    if IS_MAC and s.startswith(DATA_PREFIX + "/"):
        s = s[len(DATA_PREFIX):]
    home = str(HOME)
    ns, nh = os.path.normcase(s), os.path.normcase(home)
    if ns == nh or ns.startswith(nh.rstrip("\\/") + os.sep):
        s = "~" + s[len(home):]
    return clip_left(s, width)


def bar(part, whole, width=16):
    n = int(round(width * part / whole)) if whole else 0
    n = max(0, min(width, n))
    return "[" + "#" * n + "." * (width - n) + "]"


def header(title):
    print()
    print(bold(cyan(f"■ {title}")))


def ask(prompt, choices="yn", default="n"):
    """한 글자 답을 받는다. 입력을 받을 수 없으면 기본값(안전한 쪽)을 돌려준다."""
    hint = "/".join(ch.upper() if ch == default else ch for ch in choices)
    while True:
        try:
            ans = input(f"{prompt} [{hint}] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return "q" if "q" in choices else default
        if not ans:
            return default
        if ans.startswith(("예", "네", "응")) and "y" in choices:
            return "y"
        if ans.startswith("아니") and "n" in choices:
            return "n"
        k = ans[0] if ans[0] in choices else KO_KEYS.get(ans[0])  # 한글 자판으로 쳐도 알아듣기
        if k and k in choices:
            return k


class Progress:
    """한 줄짜리 진행 표시 (화면일 때만)."""

    def __init__(self):
        self.on = _isatty(_OUT)
        self.last = 0.0
        self.shown = False

    def show(self, text, force=False):
        if not self.on:
            return
        now = time.monotonic()
        if not force and now - self.last < 0.2:
            return
        self.last = now
        width = max(20, shutil.get_terminal_size((80, 24)).columns - 2)
        line = clip_right("  " + text, width)
        pad = "\033[K" if USE_COLOR else " " * max(0, width - dwidth(line))
        _OUT.write("\r" + line + pad)
        _OUT.flush()
        self.shown = True

    def done(self):
        if self.on and self.shown:
            width = max(20, shutil.get_terminal_size((80, 24)).columns - 2)
            _OUT.write("\r" + " " * width + "\r")
            _OUT.flush()
        self.shown = False


class Tee:
    """화면에 쓰는 내용을 파일에도 남긴다 (색상 코드는 빼고)."""
    _ansi = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

    def __init__(self, stream, f):
        self.stream, self.f = stream, f

    def write(self, s):
        self.stream.write(s)
        try:
            self.f.write(self._ansi.sub("", s))
        except (OSError, ValueError):
            pass
        return len(s)

    def flush(self):
        self.stream.flush()
        try:
            self.f.flush()
        except (OSError, ValueError):
            pass

    def isatty(self):
        return _isatty(self.stream)

    def __getattr__(self, name):
        return getattr(self.stream, name)


# ───────────────────────── 안전장치 ─────────────────────────

SENSITIVE_PARTS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".git", "chat_data"}
POSIX_GUARD = ("/bin", "/sbin", "/usr", "/etc", "/boot", "/lib", "/lib32", "/lib64", "/libx32",
               "/opt", "/snap", "/System", "/Library", "/dev", "/proc", "/sys", "/run", "/cores",
               "/var/lib", "/var/log", "/var/cache", "/var/spool", "/var/mail", "/private/etc",
               "/private/var/db", "/private/var/vm", "/private/var/root")


def _protected_set():
    roots = {HOME, HOME.parent, Path(HOME.anchor), DATA_DIR, TRASH_DIR}
    for name in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Movies",
                 "Library", "AppData", "OneDrive", "Applications", "Public", "source",
                 ".config", ".local", ".cache", "바탕 화면", "문서"):
        roots.add(HOME / name)
    roots.update(user_dirs().values())
    roots.update(P.values())
    if IS_WIN:
        roots.update(Path(f"{d}:\\") for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    else:
        for p in ("/", "/bin", "/sbin", "/usr", "/etc", "/var", "/lib", "/opt", "/boot", "/tmp",
                  "/System", "/Library", "/Applications", "/Users", "/Volumes", "/home", "/root",
                  "/mnt", "/media", "/private", "/private/var", "/private/tmp"):
            roots.add(Path(p))
    return {_norm(r) for r in roots}


def _guarded_trees():
    g = []
    if IS_WIN:
        W, PD, SD, L = P["sysroot"], P["programdata"], P["sysdrive"], P["local"]
        g.append((W, [W / "Temp", W / "SoftwareDistribution" / "Download", W / "LiveKernelReports",
                      W / "Minidump", W / "MEMORY.DMP"]))
        g.append((PD, [PD / "Microsoft" / "Windows" / "WER" / x for x in ("ReportArchive", "ReportQueue", "Temp")]
                  + [PD / "NVIDIA Corporation" / "NV_Cache"]))
        g += [(P["pf"], []), (P["pf86"], [])]
        g += [(SD / n, []) for n in ("$Recycle.Bin", "System Volume Information", "Recovery", "Boot", "EFI", "ESD")]
        g += [(L / "Kakao", []), (L / "Packages", []), (L / "Docker", []), (L / "Microsoft" / "WindowsApps", [])]
    else:
        g += [(Path(p), []) for p in POSIX_GUARD]
        lib = P["lib"]
        g.append((lib / "Mobile Documents", []))                      # iCloud Drive
        g.append((lib / "Application Support" / "MobileSync", []))    # 아이폰 백업
        g.append((lib / "Containers", [lib / "Containers" / "com.kakao.KakaoTalkMac" / "Data" / "Library" / "Caches",
                                       lib / "Containers" / "com.apple.mail" / "Data" / "Library" / "Mail Downloads"]))
    return [(_norm(r), [_norm(a) for a in allowed]) for r, allowed in g]


def is_protected(path):
    """True 이면 이 경로는 절대 지우거나 옮기지 않는다."""
    p = _norm(path)
    if p in PROTECTED:
        return True
    if _under(_norm(HOME), p):  # 홈 폴더의 상위 폴더
        return True
    if {x.lower() for x in Path(p).parts} & SENSITIVE_PARTS:
        return True
    for root, allowed in GUARDED:
        if _under(p, root) and not any(_under(p, a) for a in allowed):
            return True
    return False


def log(action, path, size=0):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{action}\t{size}\t{path}\n")
    except OSError:
        pass


# ───────────────────────── 파일 다루기 ─────────────────────────

_REPARSE = 0x400
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000   # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS


def _is_dir_link(st):
    """심볼릭 링크·정션이면 True. OneDrive 같은 클라우드 폴더, 압축된 시스템 파일은 링크가 아니다."""
    if stat.S_ISLNK(st.st_mode):
        return True
    if IS_WIN and getattr(st, "st_file_attributes", 0) & _REPARSE:
        tag = getattr(st, "st_reparse_tag", 0)
        return tag == 0 or bool(tag & 0x20000000)  # name surrogate (정션, 심볼릭 링크, 마운트)
    return False


def disk_bytes(st):
    """파일이 디스크에서 실제로 차지하는 바이트 (클라우드에만 있는 파일은 0)."""
    if IS_WIN:
        return 0 if getattr(st, "st_file_attributes", 0) & _CLOUD_ONLY else st.st_size
    blocks = getattr(st, "st_blocks", None)
    return blocks * 512 if blocks is not None else st.st_size


def _long(path):
    """Windows 에서 260자보다 긴 경로(깊은 node_modules 등)도 다룰 수 있게 \\?\\ 를 붙인다."""
    p = os.path.abspath(str(path))
    if not IS_WIN or p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def scan_tree(path):
    """(차지하는 바이트, 파일 수, 가장 최근 수정 시각). 링크는 따라가지 않는다."""
    path = _long(path)
    try:
        st0 = os.lstat(path)
    except OSError:
        return 0, 0, 0.0
    if _is_dir_link(st0):
        return 0, 0, 0.0
    if not stat.S_ISDIR(st0.st_mode):
        return disk_bytes(st0), 1, st0.st_mtime
    total = files = 0
    newest = 0.0
    seen = set()
    stack = [str(path)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
                if e.is_dir(follow_symlinks=False):
                    if not _is_dir_link(st) and (IS_WIN or st.st_dev == st0.st_dev):
                        stack.append(e.path)
                    continue
                if e.is_symlink():
                    continue
                if not IS_WIN and st.st_nlink > 1:
                    key = (st.st_dev, st.st_ino)
                    if key in seen:
                        continue
                    seen.add(key)
                total += disk_bytes(st)
                files += 1
                if st.st_mtime > newest:
                    newest = st.st_mtime
            except OSError:
                pass
    return total, files, newest


def path_size(path):
    return scan_tree(path)[0]


def _mtime(path):
    try:
        return os.lstat(path).st_mtime
    except OSError:
        return 0.0


def _listdir(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


def _make_writable(p, is_dir=False):
    try:
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE | (stat.S_IEXEC if is_dir else 0))
    except OSError:
        pass


def _unlink(p):
    for attempt in (0, 1):
        try:
            os.unlink(p)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            if attempt:
                return False
            _make_writable(p)                       # 읽기 전용 파일
            if not IS_WIN:
                _make_writable(os.path.dirname(p), True)
    return False


def _remove_tree(top):
    """폴더를 통째로 지운다 (안의 링크는 링크만 지움). (확보한 바이트, 실패 개수)."""
    freed = failed = 0
    stack = [(_long(top), False)]
    while stack:
        d, visited = stack.pop()
        if visited:
            try:
                os.rmdir(d)
            except FileNotFoundError:
                pass
            except OSError:
                _make_writable(d, True)
                try:
                    os.rmdir(d)
                except OSError:
                    failed += 1
            continue
        stack.append((d, True))
        if not IS_WIN and not os.access(d, os.W_OK | os.X_OK):
            _make_writable(d, True)
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            failed += 1
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                failed += 1
                continue
            if e.is_symlink() or _is_dir_link(st):
                try:
                    os.unlink(e.path)   # 링크·정션은 링크만 지운다 (가리키는 곳은 그대로)
                except OSError:
                    try:
                        os.rmdir(e.path)
                    except OSError:
                        failed += 1
            elif e.is_dir(follow_symlinks=False):
                stack.append((e.path, False))
            else:
                size = disk_bytes(st)
                if _unlink(e.path):
                    freed += size
                else:
                    failed += 1
    return freed, failed


def delete_now(path):
    """되살릴 수 없게 삭제. 실제로 확보한 바이트 수 (실패하면 0)."""
    path = str(path)
    if is_protected(path):
        return 0
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if _is_dir_link(st):
        return 0   # 링크는 건드리지 않는다 (사용자가 일부러 옮겨 둔 것일 수 있음)
    if stat.S_ISDIR(st.st_mode):
        freed = _remove_tree(path)[0]
    else:
        freed = disk_bytes(st) if _unlink(path) else 0
    if freed > 0:
        log("삭제", path, freed)
    return freed


def junk_children(d, min_days=0, skip=(), an=None):
    """폴더 d 바로 아래에서 지울 것: [(경로, 크기)]. min_days 안에 바뀐 것은 뺀다."""
    out = []
    cutoff = time.time() - min_days * DAY
    try:
        with os.scandir(d) as it:
            entries = list(it)
    except OSError:
        return out
    for e in entries:
        low = e.name.lower()
        if skip and any(low.startswith(s) for s in skip):
            continue
        try:
            st = e.stat(follow_symlinks=False)
            if e.is_symlink() or _is_dir_link(st):
                continue
            if e.is_dir(follow_symlinks=False):
                cached = an.size_of(e.path) if (an is not None and not min_days) else None
                if cached is not None:
                    size, newest = cached, st.st_mtime
                else:
                    size, _, newest = scan_tree(e.path)
                    newest = newest or st.st_mtime  # 빈 폴더면 폴더 자체의 시각
            else:
                size, newest = disk_bytes(st), st.st_mtime
        except OSError:
            continue
        if min_days and newest > cutoff:
            continue
        out.append((e.path, size))
    return out


# ───────────────────────── 보관함 (되살리기 가능) ─────────────────────────

def _load_index():
    try:
        items = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or "id" not in it:
            continue
        if "files" not in it:  # 1.x 형식 → 2.x 형식
            orig = it.get("orig", "")
            it = {"id": it["id"], "root": str(TRASH_DIR), "size": it.get("size", 0),
                  "when": it.get("when", 0), "reason": it.get("reason", ""), "label": orig,
                  "files": [{"orig": orig, "name": os.path.basename(orig), "size": it.get("size", 0)}]}
        out.append(it)
    return out


def _save_index(items):
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INDEX_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(INDEX_FILE))


def trash_roots():
    roots = {_norm(TRASH_DIR)}
    roots.update(_norm(it.get("root") or TRASH_DIR) for it in _load_index())
    return roots


def _mount_root(path):
    """path 가 들어 있는 드라이브(볼륨)의 맨 위 폴더."""
    p = os.path.abspath(str(path))
    if IS_WIN:
        drive = os.path.splitdrive(p)[0]
        if not drive or drive.startswith("\\\\"):
            return None  # 네트워크 경로
        return drive + "\\"
    try:
        dev = os.lstat(p).st_dev
    except OSError:
        return None
    while True:
        parent = os.path.dirname(p)
        if parent == p:
            return p
        try:
            if os.lstat(parent).st_dev != dev:
                return p
        except OSError:
            return p
        p = parent


def _hide(path):
    if IS_WIN:
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)
        except Exception:
            pass


def _volume_trash(path):
    """path 와 같은 드라이브에 있는 보관함 폴더. 드라이브가 다르면 옮길 때 복사가 일어나
    오히려 공간이 줄어드므로, 반드시 같은 드라이브에 둔다. 만들 수 없으면 None."""
    try:
        dev = os.lstat(path).st_dev
    except OSError:
        return None
    cands = [str(TRASH_DIR)]
    root = _mount_root(path)
    if root:
        cands.append(os.path.join(root, ".atuo-trash" if IS_WIN else ".atuo-trash-%d" % os.getuid()))
    for cand in cands:
        existed = os.path.isdir(cand)
        try:
            os.makedirs(cand, exist_ok=True)
            if os.stat(cand).st_dev == dev:
                if not existed and cand != str(TRASH_DIR):
                    _hide(cand)
                return cand
        except OSError:
            continue
        if not existed and cand != str(TRASH_DIR):
            try:
                os.rmdir(cand)
            except OSError:
                pass
    return None


def quarantine(paths, reason, label=None):
    """파일·폴더를 같은 드라이브의 보관함으로 옮긴다 (복사하지 않아서 금방 끝남).
    여러 개를 주면 한 묶음으로 보관한다. 옮긴 바이트 수를 돌려준다."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    paths = [os.path.abspath(str(p)) for p in paths]
    troots = trash_roots()
    paths = [p for p in paths if os.path.lexists(p) and not is_protected(p)
             and not any(_under(_norm(p), t) for t in troots)]
    if not paths:
        return 0
    by_dev = defaultdict(list)
    for p in paths:
        try:
            by_dev[os.lstat(p).st_dev].append(p)
        except OSError:
            pass
    if len(by_dev) > 1:  # 드라이브가 여러 개면 드라이브마다 따로 보관
        return sum(quarantine(g, reason, label) for g in by_dev.values())
    root = _volume_trash(paths[0])
    if not root:
        print(red("   같은 드라이브에 보관함을 만들 수 없어 옮기지 못했습니다."))
        return 0
    item_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    dest = os.path.join(root, item_id)
    try:
        os.makedirs(dest)
    except OSError as e:
        print(red(f"   보관함을 만들지 못했습니다: {e}"))
        return 0
    moved, used = [], set()
    for p in paths:
        size = path_size(p)
        name = os.path.basename(p.rstrip("\\/")) or "item"
        base, ext = os.path.splitext(name)
        n = 1
        while name.lower() in used:
            n += 1
            name = f"{base} ({n}){ext}"
        try:
            os.rename(p, os.path.join(dest, name))   # 같은 드라이브 안에서 이름만 바꿈
        except OSError as e:
            print(red(f"   옮기지 못했습니다: {short(p, 50)} ({e.strerror or e})"))
            continue
        used.add(name.lower())
        moved.append({"orig": p, "name": name, "size": size})
        log("보관함으로", p, size)
    if not moved:
        try:
            os.rmdir(dest)
        except OSError:
            pass
        return 0
    total = sum(m["size"] for m in moved)
    items = _load_index()
    items.append({"id": item_id, "root": root, "files": moved, "size": total, "when": time.time(),
                  "reason": reason,
                  "label": label or (moved[0]["orig"] if len(moved) == 1 else f"파일 {len(moved)}개")})
    _save_index(items)
    return total


def _item_dir(it):
    return os.path.join(it.get("root") or str(TRASH_DIR), it["id"])


def _move_back(src, dest):
    """되살리기. 1.x 버전은 다른 드라이브의 파일도 홈 폴더로 옮겼으므로 그때는 복사해서 되돌린다."""
    try:
        os.rename(src, dest)
    except OSError as e:
        if e.errno == 18 or getattr(e, "winerror", None) == 17:  # 다른 드라이브
            shutil.move(src, dest)
        else:
            raise


def _empty_items(items):
    freed = 0
    for it in items:
        freed += _remove_tree(_item_dir(it))[0]
        log("보관함 비움", it.get("label", ""), it.get("size", 0))
    return freed


def purge_expired():
    items = _load_index()
    old = [it for it in items if time.time() - it.get("when", 0) > KEEP_DAYS * DAY]
    if not old:
        return 0
    freed = _empty_items(old)
    _save_index([it for it in items if it not in old])
    return freed


def cmd_restore(_opts=None):
    items = _load_index()
    header("보관함")
    if not items:
        print("  보관함이 비어 있습니다.")
        return
    for i, it in enumerate(items, 1):
        left = max(0, KEEP_DAYS - int((time.time() - it.get("when", 0)) / DAY))
        print(f"  {i:>3}. {human(it.get('size', 0)):>9}  {short(it.get('label', ''), 55)}  "
              + dim(f"({it.get('reason', '')}, {left}일 뒤 자동 삭제)"))
    try:
        raw = input("\n되살릴 번호 (여러 개는 쉼표, 전부는 all, 취소는 Enter): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return
    if not raw:
        return
    picks = set(range(len(items))) if raw == "all" else {
        int(x) - 1 for x in raw.replace(" ", "").split(",") if x.isdigit()}
    remain = []
    for i, it in enumerate(items):
        if i not in picks:
            remain.append(it)
            continue
        left = []
        for f in it["files"]:
            src = os.path.join(_item_dir(it), f["name"])
            dest = f["orig"]
            if os.path.lexists(dest):
                base, ext = os.path.splitext(dest)
                dest = f"{base} (복구됨){ext}"
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                _move_back(src, dest)
                log("복구", dest, f.get("size", 0))
                print(green(f"  되살림: {short(dest)}"))
            except OSError as e:
                print(red(f"  실패: {short(f['orig'])} ({e.strerror or e})"))
                left.append(f)
        if left:
            it = dict(it, files=left, size=sum(f.get("size", 0) for f in left))
            remain.append(it)
        else:
            try:
                os.rmdir(_item_dir(it))
            except OSError:
                pass
    _save_index(remain)


def cmd_empty(_opts=None):
    items = _load_index()
    total = sum(it.get("size", 0) for it in items)
    header("보관함 비우기")
    if not items:
        print("  보관함이 비어 있습니다.")
        return
    print(f"  {len(items)}묶음, {bold(human(total))}. 비우면 되살릴 수 없습니다.")
    if ask("  정말 비울까요?") == "y":
        freed = _empty_items(items)
        _save_index([])
        print(green(f"  {human(freed)} 확보했습니다."))


# ───────────────────────── 운영체제 도우미 ─────────────────────────

def reg_get(hive, path, name, default=None, view=0):
    if not IS_WIN:
        return default
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def reg_exists(hive, path, view=0):
    if not IS_WIN:
        return False
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view):
            return True
    except OSError:
        return False


def _decode(b, enc):
    try:
        return b.decode(enc, errors="replace")
    except LookupError:
        return b.decode("utf-8", errors="replace")


def _run(cmd, timeout=60, enc=None):
    """명령을 실행하고 (종료 코드, 출력)을 돌려준다. 실행할 수 없으면 (-1, '')."""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return -1, ""
    return r.returncode, _decode(r.stdout or b"", enc or ("oem" if IS_WIN else "utf-8"))


def _run_live(cmd):
    """화면에 진행 상황이 그대로 보이게 실행한다."""
    try:
        return subprocess.run(cmd).returncode
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        print(red(f"   실행하지 못했습니다: {e}"))
        return -1


def sys32(name):
    """Windows 기본 도구의 경로. 32비트 파이썬에서도 64비트 도구를 쓰도록 Sysnative 를 먼저 본다."""
    if not IS_WIN:
        return name
    native = os.path.join(str(P["sysroot"]), "Sysnative", name)
    if os.path.exists(native):
        return native
    full = os.path.join(str(P["sysroot"]), "System32", name)
    return full if os.path.exists(full) else os.path.basename(name)


def powershell(script, timeout=600):
    pre = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$ProgressPreference='SilentlyContinue';"
    exe = sys32(os.path.join("WindowsPowerShell", "v1.0", "powershell.exe"))
    return _run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-Command", pre + script], timeout, "utf-8")


def ps_json(script, timeout=120):
    rc, out = powershell(f"@({script}) | ConvertTo-Json -Compress -Depth 3", timeout)
    try:
        data = json.loads(out.strip().lstrip("\ufeff") or "null")
    except ValueError:
        return []
    if data is None:
        return []
    return data if isinstance(data, list) else [data]


def is_admin():
    if IS_WIN:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def relaunch_as_admin(args):
    """사용자 계정 컨트롤(UAC) 창을 띄워 관리자 권한으로 새 창에서 다시 실행한다."""
    params = subprocess.list2cmdline([os.path.abspath(sys.argv[0])] + list(args))
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    except Exception:
        return False
    return rc > 32


def reboot_pending():
    if not IS_WIN:
        return False
    H, v = winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY
    return (reg_exists(H, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending", v)
            or reg_exists(H, r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired", v))


def ram_total():
    if IS_WIN:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        try:
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.ullTotalPhys
        except Exception:
            pass
        return 0
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 0


def _rb_struct():
    class SHQUERYRBINFO(ctypes.Structure):
        _pack_ = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1
        _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]
    return SHQUERYRBINFO


def recycle_bin_info():
    """Windows 휴지통의 (크기, 개수). 알 수 없으면 (None, None)."""
    if not IS_WIN:
        return None, None
    try:
        S = _rb_struct()
        info = S()
        info.cbSize = ctypes.sizeof(S)
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
            return int(info.i64Size), int(info.i64NumItems)
    except Exception:
        pass
    return None, None


def empty_recycle_bin():
    try:
        ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x1 | 0x2 | 0x4)  # 묻지 않음, 진행창·소리 없음
    except Exception:
        return False
    return recycle_bin_info()[0] == 0


def running_processes():
    """실행 중인 프로그램 이름(소문자) 집합."""
    names = set()
    if IS_WIN:
        for row in csv.reader(_run(["tasklist", "/fo", "csv", "/nh"])[1].splitlines()):
            if row:
                names.add(row[0].lower())
    else:
        for line in _run(["ps", "-axo", "comm="])[1].splitlines():
            if line.strip():
                names.add(os.path.basename(line.strip()).lower())
    return names


def open_folder(path):
    path = str(path)
    if os.path.isfile(path):
        path = os.path.dirname(path)
    try:
        if IS_WIN:
            os.startfile(path)  # 탐색기로 열기
        elif IS_MAC:
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, AttributeError):
        return False


def _free(path):
    try:
        return shutil.disk_usage(str(path)).free
    except OSError:
        return 0


def _linux_mounts():
    out = []
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                dev, mnt, fs = parts[:3]
                if not dev.startswith("/dev/") or dev.startswith("/dev/loop") or fs in ("squashfs", "iso9660"):
                    continue
                if mnt.startswith("/boot") or mnt.startswith("/snap/"):
                    continue
                out.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), mnt))
    except OSError:
        pass
    return out


def drives():
    """[(이름, 경로, disk_usage)] 연결된 드라이브 목록."""
    out = []
    if IS_WIN:
        try:
            k32 = ctypes.windll.kernel32
            mask = k32.GetLogicalDrives()
        except Exception:
            k32, mask = None, (1 << 26) - 1
        for i in range(26):
            if not mask >> i & 1:
                continue
            root = chr(65 + i) + ":\\"
            try:  # 하드디스크(3)와 USB(2)만. 네트워크·CD 드라이브는 느리거나 의미가 없다
                if k32 is not None and k32.GetDriveTypeW(root) not in (2, 3):
                    continue
                du = shutil.disk_usage(root)
            except OSError:
                continue
            if du.total:
                out.append((root[:2], root, du))
        return out
    seen = set()
    cands = ["/", str(HOME)]
    if IS_MAC:
        cands = [DATA_PREFIX, "/"] + [os.path.join("/Volumes", x) for x in _listdir("/Volumes")]
    else:
        cands += _linux_mounts()
    for m in cands:
        try:
            st = os.stat(m)
            du = shutil.disk_usage(m)
        except OSError:
            continue
        key = (du.total, du.free) if IS_MAC else st.st_dev
        if key in seen or du.total < GB:  # 아주 작은 볼륨(부팅·복구용)은 보여 주지 않음
            continue
        seen.add(key)
        name = "Macintosh HD" if m in (DATA_PREFIX, "/") and IS_MAC else m
        out.append((name, m, du))
    return out


def system_root():
    if SANDBOX:  # 테스트: 진짜 드라이브 대신 가짜 홈 폴더 옆의 _sys 폴더를 훑는다
        return str(HOME.parent / "_sys")
    if IS_WIN:
        return str(P["sysdrive"])
    return "/"


def android_sdk():
    for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        v = None if SANDBOX else os.environ.get(k)
        if v:
            return Path(v)
    if IS_WIN:
        return P["local"] / "Android" / "Sdk"
    if IS_MAC:
        return P["lib"] / "Android" / "sdk"
    return HOME / "Android" / "Sdk"


# ───────────────────────── 알려진 위치 (무엇이 공간을 쓰는지) ─────────────────────────

class Spot:
    """잘 알려진 폴더 하나와 그것을 어떻게 다룰지.

    kind  junk   : 다시 만들어지는 임시파일·캐시 → 한 번 묻고 삭제
          dev    : 다시 받을 수 있는 개발 도구 캐시 → 항목마다 묻고 삭제 (또는 공식 명령)
          review : 지워도 되지만 다시 받는 데 오래 걸리는 것 → 묻고 삭제
          info   : 직접 판단할 것 → 크기와 방법만 안내
          system : 운영체제 영역 → 시스템 정리(공식 도구)에서 처리
          keep   : 지우면 안 되는 것 → 크기와 이유만 안내
    """

    def __init__(self, key, label, paths, kind="junk", note="", days=0, close=(), cmd=None,
                 children=None, skip=(), fallback=True):
        self.key, self.label, self.paths, self.kind, self.note = key, label, paths, kind, note
        self.days, self.close, self.cmd, self.skip, self.fallback = days, close, cmd, skip, fallback
        self.children = kind in ("junk", "dev", "review") if children is None else children

    def existing(self):
        out, seen = [], set()
        for p in self.paths:
            if isinstance(p, tuple):  # (기준 폴더, glob 패턴)
                base, pat = p
                cands = sorted(glob(os.path.join(glob_escape(str(base)), pat)))
            else:
                cands = [str(p)]
            for x in cands:
                k = _norm(x)
                if k not in seen and os.path.lexists(x):
                    seen.add(k)
                    out.append(x)
        return out


PROFILE_CACHES = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache")
BROWSER_CACHES = ("ShaderCache", "GrShaderCache", "GraphiteDawnCache")
ELECTRON_CACHES = PROFILE_CACHES
CONDA_DIRS = ("anaconda3", "miniconda3", "miniforge3", "mambaforge", ".conda")
HF_SKIP = ("token", "stored_tokens")
MODEL_CACHES = ("huggingface", "torch", "lm-studio", "whisper")


def _common_dev(H, S):
    add = S.append
    add(Spot("gradle", "Gradle 캐시 (안드로이드·자바 빌드)",
             [H / ".gradle" / "caches", H / ".gradle" / "wrapper" / "dists", H / ".gradle" / "daemon"],
             kind="dev", close=("java.exe", "studio64.exe", "idea64.exe", "java", "studio", "idea"),
             note="다음 빌드 때 다시 받음 (오래 걸릴 수 있음)"))
    add(Spot("maven", "Maven 저장소", [H / ".m2" / "repository"], kind="dev",
             note="다음 빌드 때 다시 받음. 직접 mvn install 한 라이브러리도 지워짐"))
    add(Spot("cargo", "Rust cargo 캐시", [H / ".cargo" / "registry" / "cache", H / ".cargo" / "registry" / "src",
                                          H / ".cargo" / "git" / "checkouts"], kind="dev"))
    add(Spot("gomod", "Go 모듈 캐시", [H / "go" / "pkg" / "mod"], kind="dev", cmd=["go", "clean", "-modcache"]))
    add(Spot("avdsnap", "안드로이드 에뮬레이터 빠른 부팅 스냅샷",
             [(H / ".android" / "avd", "*.avd" + os.sep + "snapshots")], kind="dev",
             close=("emulator.exe", "qemu-system-x86_64.exe", "emulator", "qemu-system-x86_64", "qemu-system-aarch64"),
             note="다음 실행 때 처음부터 부팅 (조금 느림)"))
    add(Spot("hf", "Hugging Face AI 모델", [H / ".cache" / "huggingface"], kind="review", skip=HF_SKIP,
             note="지우면 다음에 다시 받아야 함 (로그인 정보는 남김)"))
    add(Spot("torch", "PyTorch 모델", [H / ".cache" / "torch"], kind="review", note="지우면 다음에 다시 받아야 함"))
    add(Spot("ollama", "Ollama AI 모델", [H / ".ollama" / "models"], kind="info",
             note="'ollama list' 로 보고 'ollama rm 모델이름' 으로 안 쓰는 것만 지우세요"))
    add(Spot("lmstudio", "LM Studio AI 모델", [H / ".lmstudio" / "models", H / ".cache" / "lm-studio" / "models"],
             kind="info", note="LM Studio 앱에서 안 쓰는 모델을 지우세요"))
    add(Spot("avd", "안드로이드 에뮬레이터", [(H / ".android" / "avd", "*.avd")], kind="info",
             note="Android Studio → Device Manager 에서 안 쓰는 기기 삭제"))
    add(Spot("sysimg", "안드로이드 시스템 이미지", [android_sdk() / "system-images"], kind="info",
             note="Android Studio → SDK Manager 에서 안 쓰는 버전 체크 해제"))
    add(Spot("vbox", "VirtualBox 가상 머신", [H / "VirtualBox VMs"], kind="info",
             note="VirtualBox 에서 안 쓰는 가상 머신을 '제거 → 모든 파일 삭제'"))


def _win_catalog():
    H, L, R, LL = P["home"], P["local"], P["roaming"], P["locallow"]
    W, PD, SD = P["sysroot"], P["programdata"], P["sysdrive"]
    S = []
    add = S.append
    sep = os.sep
    # 바로 지워도 되는 것
    add(Spot("temp", "임시 파일", [P["temp"]], days=1, note="하루 넘게 지난 것만"))
    add(Spot("d3d", "DirectX 셰이더 캐시", [L / "D3DSCache"], note="자동으로 다시 만들어짐"))
    add(Spot("gpu", "그래픽카드 셰이더 캐시",
             [L / "NVIDIA" / "DXCache", L / "NVIDIA" / "GLCache", R / "NVIDIA" / "ComputeCache",
              L / "AMD" / "DxCache", L / "AMD" / "DxcCache", L / "AMD" / "GLCache", L / "AMD" / "VkCache",
              LL / "Intel" / "ShaderCache"], note="자동으로 다시 만들어짐"))
    add(Spot("crash", "프로그램 오류 덤프", [L / "CrashDumps"]))
    add(Spot("wer", "오류 보고서", [L / "Microsoft" / "Windows" / "WER"]))
    for name, base, exe in (("Chrome", L / "Google" / "Chrome" / "User Data", "chrome.exe"),
                            ("Edge", L / "Microsoft" / "Edge" / "User Data", "msedge.exe"),
                            ("웨일", L / "Naver" / "Naver Whale" / "User Data", "whale.exe"),
                            ("Brave", L / "BraveSoftware" / "Brave-Browser" / "User Data", "brave.exe")):
        add(Spot("br-" + exe, f"{name} 캐시", [(base, "*" + sep + x) for x in PROFILE_CACHES]
                 + [base / x for x in BROWSER_CACHES], close=(exe,), note="로그인·북마크·방문 기록은 그대로"))
    ff = L / "Mozilla" / "Firefox" / "Profiles"
    add(Spot("firefox", "Firefox 캐시", [(ff, "*" + sep + "cache2"), (ff, "*" + sep + "startupCache")],
             close=("firefox.exe",)))
    for name, base, exe in (("Discord", R / "discord", "discord.exe"), ("Slack", R / "Slack", "slack.exe"),
                            ("Notion", R / "Notion", "notion.exe")):
        add(Spot("app-" + exe, f"{name} 캐시", [base / x for x in ELECTRON_CACHES], close=(exe,)))
    add(Spot("vscode", "VS Code 캐시",
             [R / "Code" / x for x in ELECTRON_CACHES + ("CachedData", "CachedExtensionVSIXs", "logs")],
             close=("code.exe",)))
    add(Spot("adobe", "Adobe 미디어 캐시",
             [R / "Adobe" / "Common" / x for x in ("Media Cache Files", "Media Cache", "Peak Files")],
             close=("adobe premiere pro.exe", "afterfx.exe")))
    # 다시 받을 수 있는 개발 도구 캐시
    add(Spot("pip", "파이썬 pip 캐시", [L / "pip" / "Cache", L / "pip" / "cache"], kind="dev",
             note="다음 설치 때 다시 받음"))
    add(Spot("uv", "파이썬 uv 캐시", [L / "uv" / "cache"], kind="dev", cmd=["uv", "cache", "clean"]))
    add(Spot("poetry", "Poetry 캐시", [L / "pypoetry" / "Cache"], kind="dev", skip=("virtualenvs",),
             note="Poetry 가상환경은 그대로 둠"))
    add(Spot("conda", "아나콘다(conda) 패키지 캐시",
             [b / x / "pkgs" for b in (H, L, PD) for x in CONDA_DIRS], kind="dev",
             cmd=["conda", "clean", "--all", "-y"], fallback=False,
             note="설치된 환경은 그대로 둠. 환경이 같이 쓰는 파일은 남아서 실제로 비는 양은 더 적을 수 있음"))
    add(Spot("npm", "npm 캐시", [L / "npm-cache"], kind="dev"))
    add(Spot("yarn", "Yarn 캐시", [L / "Yarn" / "Cache", L / "Yarn" / "Berry" / "cache"], kind="dev"))
    add(Spot("pnpm", "pnpm 저장소", [L / "pnpm" / "store", L / "pnpm-store"], kind="dev",
             cmd=["pnpm", "store", "prune"], fallback=False))
    add(Spot("nuget", "NuGet 패키지 캐시", [H / ".nuget" / "packages", L / "NuGet" / "v3-cache",
                                           L / "NuGet" / "plugins-cache"], kind="dev",
             cmd=["dotnet", "nuget", "locals", "all", "--clear"]))
    add(Spot("gobuild", "Go 빌드 캐시", [L / "go-build"], kind="dev"))
    _common_dev(H, S)
    # 직접 판단할 것
    add(Spot("docker", "Docker 가상 디스크", [(L / "Docker" / "wsl", "*" + sep + "*.vhdx")], kind="info",
             note="이미지를 지워도 파일이 저절로 줄지 않음 → 아래 '가상 디스크 줄이기' 참고"))
    add(Spot("wsl", "WSL 리눅스 가상 디스크",
             [(L / "Packages", "*" + sep + "LocalState" + sep + "ext4.vhdx"), (L / "wsl", "*" + sep + "ext4.vhdx")],
             kind="info", note="리눅스 안에서 지워도 저절로 줄지 않음 → 아래 '가상 디스크 줄이기' 참고"))
    add(Spot("iphone", "아이폰 백업", [R / "Apple Computer" / "MobileSync" / "Backup",
                                     H / "Apple" / "MobileSync" / "Backup"], kind="info",
             note="iTunes·Apple 기기 앱에서 오래된 백업 삭제"))
    add(Spot("onedrive", "OneDrive", [(H, "OneDrive*")], kind="info",
             note="탐색기에서 폴더 우클릭 → '공간 확보' 하면 클라우드에만 남김"))
    add(Spot("steam", "Steam 게임", [P["pf86"] / "Steam" / "steamapps"], kind="info",
             note="Steam 에서 안 하는 게임 제거"))
    add(Spot("abqtemp", "C:\\temp (Abaqus 기본 작업 폴더)", [SD / "temp"], kind="info",
             note="해석 파일 정리에서 함께 검사함"))
    add(Spot("kakao", "카카오톡 대화·사진 저장소", [L / "Kakao"], kind="keep",
             note="폴더를 직접 지우면 대화가 사라질 수 있음 → 카카오톡 설정에서 정리"))
    # Windows 시스템 영역
    add(Spot("winold", "이전 Windows (Windows.old)", [SD / "Windows.old"], kind="system",
             note="업그레이드 전 Windows. 지우면 이전 버전으로 되돌릴 수 없음"))
    add(Spot("winupd", "Windows 업데이트 다운로드", [W / "SoftwareDistribution" / "Download"], kind="system",
             note="이미 설치된 업데이트 파일"))
    add(Spot("winsetup", "Windows 설치 임시 파일", [SD / "$WINDOWS.~BT", SD / "$Windows.~WS", SD / "$GetCurrent"],
             kind="system"))
    add(Spot("dosvc", "배달 최적화 캐시",
             [W / "ServiceProfiles" / "NetworkService" / "AppData" / "Local" / "Microsoft" / "Windows" / "DeliveryOptimization",
              W / "SoftwareDistribution" / "DeliveryOptimization"], kind="system", note="업데이트를 나눠 받는 캐시"))
    add(Spot("sysdump", "시스템 오류 덤프", [W / "MEMORY.DMP", W / "Minidump", W / "LiveKernelReports"], kind="system",
             note="블루스크린 등 오류 기록. 문제 해결 중이 아니면 지워도 됨"))
    add(Spot("syswer", "시스템 오류 보고서", [PD / "Microsoft" / "Windows" / "WER"], kind="system"))
    add(Spot("wintemp", "Windows 임시 파일", [W / "Temp"], kind="system"))
    add(Spot("hiberfil", "최대 절전 파일 (hiberfil.sys)", [SD / "hiberfil.sys"], kind="system",
             note="줄이거나 끌 수 있음"))
    add(Spot("restore", "시스템 복원 지점", [SD / "System Volume Information"], kind="system",
             note="오래된 복원 지점 정리 가능"))
    add(Spot("winsxs", "Windows 구성 요소 저장소 (WinSxS)", [W / "WinSxS"], kind="system",
             note="직접 지우면 안 됨. DISM 으로만 정리 (실제보다 크게 보임)"))
    add(Spot("installer", "Windows 설치 관리자 캐시", [W / "Installer"], kind="keep",
             note="절대 직접 지우지 마세요 (프로그램 제거·업데이트가 망가짐)"))
    add(Spot("pkgcache", "프로그램 설치 캐시 (Package Cache)", [PD / "Package Cache"], kind="keep",
             note="지우면 프로그램 복구·제거가 안 될 수 있음"))
    add(Spot("search", "Windows 검색 색인", [PD / "Microsoft" / "Search" / "Data"], kind="info",
             note="너무 크면 '색인 옵션 → 고급 → 다시 작성'"))
    add(Spot("drivers", "드라이버 저장소", [W / "System32" / "DriverStore" / "FileRepository"], kind="info",
             note="시스템 정리의 디스크 정리가 예전 드라이버를 정리함"))
    add(Spot("pagefile", "가상 메모리 파일", [SD / "pagefile.sys", SD / "swapfile.sys"], kind="keep",
             note="Windows 가 관리. 건드리지 마세요"))
    add(Spot("windows", "Windows 시스템 폴더", [W], kind="keep", note="직접 지우지 마세요 (정리는 시스템 정리에서)"))
    add(Spot("pfiles", "설치된 프로그램", [P["pf"], P["pf86"]], kind="info", note="안 쓰는 앱 정리에서 제거"))
    return S


def _mac_catalog():
    H, lib = P["home"], P["lib"]
    dev = lib / "Developer"
    S = []
    add = S.append
    caches = lib / "Caches"
    for key, name, path, close in (("br-chrome", "Chrome", caches / "Google" / "Chrome", ("google chrome",)),
                                   ("br-edge", "Edge", caches / "Microsoft Edge", ("microsoft edge",)),
                                   ("firefox", "Firefox", caches / "Firefox", ("firefox",)),
                                   ("spotify", "Spotify", caches / "com.spotify.client", ("spotify",))):
        add(Spot(key, f"{name} 캐시", [path], close=close))
    add(Spot("caches", "앱 캐시", [caches], days=1,
             skip=("com.apple.", "cloudkit", "familycircle", "google", "microsoft edge", "firefox",
                   "com.spotify.client", "jetbrains"),
             note="앱들이 다시 만듦 (Apple 기본 앱 캐시, 오늘 쓴 캐시는 건드리지 않음)"))
    add(Spot("devcache", "개발 도구 캐시 (~/.cache)", [P["cache"]], days=1,
             skip=MODEL_CACHES + ("jetbrains", "pypoetry", "ms-playwright"),
             note="다시 만들어짐 (AI 모델, 오늘 쓴 캐시는 건드리지 않음)"))
    add(Spot("logs", "로그 파일", [lib / "Logs"], days=7))
    add(Spot("xcodedd", "Xcode 빌드 캐시 (DerivedData)", [dev / "Xcode" / "DerivedData"], close=("xcode",)))
    add(Spot("simcache", "iOS 시뮬레이터 캐시", [dev / "CoreSimulator" / "Caches"]))
    add(Spot("kakaomac", "카카오톡 캐시", [lib / "Containers" / "com.kakao.KakaoTalkMac" / "Data" / "Library" / "Caches"],
             close=("kakaotalk",)))
    add(Spot("maildl", "메일 첨부파일 임시 보관", [lib / "Containers" / "com.apple.mail" / "Data" / "Library" / "Mail Downloads"]))
    add(Spot("devsupport", "iOS 기기 지원 파일", [dev / "Xcode" / "iOS DeviceSupport"], kind="dev",
             note="기기를 다시 연결하면 다시 만들어짐"))
    add(Spot("npm", "npm 캐시", [H / ".npm" / "_cacache"], kind="dev"))
    add(Spot("conda", "아나콘다(conda) 패키지 캐시", [H / x / "pkgs" for x in CONDA_DIRS], kind="dev",
             cmd=["conda", "clean", "--all", "-y"], fallback=False,
             note="설치된 환경은 그대로 둠. 환경이 같이 쓰는 파일은 남아서 실제로 비는 양은 더 적을 수 있음"))
    add(Spot("nuget", "NuGet 패키지 캐시", [H / ".nuget" / "packages"], kind="dev"))
    _common_dev(H, S)
    add(Spot("archives", "Xcode 앱 보관 (Archives)", [dev / "Xcode" / "Archives"], kind="info",
             note="출시한 앱의 오류 분석에 필요할 수 있음. Xcode Organizer 에서 정리"))
    add(Spot("simdev", "iOS 시뮬레이터 기기", [dev / "CoreSimulator" / "Devices"], kind="info",
             note="터미널에서 'xcrun simctl delete unavailable' 로 안 쓰는 것 정리"))
    add(Spot("iphone", "아이폰 백업", [lib / "Application Support" / "MobileSync" / "Backup"], kind="info",
             note="Finder → 기기 선택 → '백업 관리'에서 오래된 백업 삭제"))
    add(Spot("docker", "Docker 가상 디스크", [lib / "Containers" / "com.docker.docker" / "Data" / "vms"], kind="info",
             note="Docker Desktop → Settings → Resources 에서 디스크 크기 조절"))
    add(Spot("icloud", "iCloud Drive", [lib / "Mobile Documents"], kind="info",
             note="Finder 에서 파일 우클릭 → '다운로드 제거' 하면 클라우드에만 남김"))
    add(Spot("photos", "사진 보관함", [(H / "Pictures", "*.photoslibrary")], kind="keep",
             note="사진 앱에서 정리 (폴더를 직접 건드리지 마세요)"))
    add(Spot("kakaodata", "카카오톡 대화 저장소", [lib / "Containers" / "com.kakao.KakaoTalkMac"], kind="keep",
             note="카카오톡 설정에서 정리"))
    return S


def _linux_catalog():
    H, cache = P["home"], P["cache"]
    S = []
    add = S.append
    for key, name, sub, close in (("br-chrome", "Chrome", "google-chrome", ("chrome",)),
                                  ("br-chromium", "Chromium", "chromium", ("chromium", "chromium-browse")),
                                  ("br-brave", "Brave", "BraveSoftware", ("brave",)),
                                  ("firefox", "Firefox", "mozilla", ("firefox", "firefox-bin"))):
        add(Spot(key, f"{name} 캐시", [cache / sub], close=close))
    add(Spot("cache", "앱 캐시 (~/.cache)", [cache], days=1,
             skip=MODEL_CACHES + ("google", "chromium", "bravesoftware", "mozilla", "jetbrains",
                                  "pypoetry", "ms-playwright"),
             note="앱들이 다시 만듦 (AI 모델, 오늘 쓴 캐시는 건드리지 않음)"))
    add(Spot("thumbs", "옛 썸네일", [H / ".thumbnails"]))
    add(Spot("npm", "npm 캐시", [H / ".npm" / "_cacache"], kind="dev"))
    add(Spot("conda", "아나콘다(conda) 패키지 캐시", [H / x / "pkgs" for x in CONDA_DIRS], kind="dev",
             cmd=["conda", "clean", "--all", "-y"], fallback=False,
             note="설치된 환경은 그대로 둠. 환경이 같이 쓰는 파일은 남아서 실제로 비는 양은 더 적을 수 있음"))
    add(Spot("nuget", "NuGet 패키지 캐시", [H / ".nuget" / "packages"], kind="dev"))
    _common_dev(H, S)
    for s in S:   # ~/.cache 아래 모델은 XDG 위치를 따른다
        if s.key in ("hf", "torch"):
            s.paths = [cache / ("huggingface" if s.key == "hf" else "torch")]
    add(Spot("flatpak", "Flatpak 앱", [P["share"] / "flatpak"], kind="info", note="'flatpak uninstall --unused' 로 정리"))
    add(Spot("steam", "Steam 게임", [P["share"] / "Steam" / "steamapps"], kind="info", note="Steam 에서 안 하는 게임 제거"))
    add(Spot("apt", "apt 패키지 캐시", [Path("/var/cache/apt/archives")], kind="system", note="sudo apt-get clean"))
    add(Spot("journal", "시스템 로그 (journal)", [Path("/var/log/journal")], kind="system",
             note="sudo journalctl --vacuum-size=200M"))
    add(Spot("snaps", "snap 패키지", [Path("/var/lib/snapd/snaps")], kind="system", note="예전 버전(disabled) 정리 가능"))
    add(Spot("docker", "Docker 데이터", [Path("/var/lib/docker")], kind="info", note="docker system prune 으로 정리"))
    return S


def catalog():
    if IS_WIN:
        return _win_catalog()
    if IS_MAC:
        return _mac_catalog()
    return _linux_catalog()


IDE_RE = re.compile(r"^(AndroidStudio(?:Preview)?|IntelliJIdea|IdeaIC|PyCharm|PyCharmCE|CLion|WebStorm|GoLand|"
                    r"Rider|DataGrip|PhpStorm|RubyMine|RustRover|DataSpell)(\d{4})\.(\d+)$", re.I)


def old_ide_dirs():
    """업데이트 후 남은 예전 버전 Android Studio·JetBrains IDE 폴더 [(경로, 제품, 버전)]."""
    if IS_WIN:
        bases = [P["local"] / "Google", P["roaming"] / "Google", P["local"] / "JetBrains", P["roaming"] / "JetBrains"]
    elif IS_MAC:
        lib = P["lib"]
        bases = [lib / x / y for x in ("Caches", "Application Support", "Logs") for y in ("Google", "JetBrains")]
    else:
        bases = [P[x] / y for x in ("cache", "config", "share") for y in ("Google", "JetBrains")]
    found = defaultdict(list)
    for b in bases:
        for name in _listdir(b):
            m = IDE_RE.match(name)
            if m and os.path.isdir(os.path.join(str(b), name)):
                found[m.group(1).lower()].append(((int(m.group(2)), int(m.group(3))), os.path.join(str(b), name)))
    out = []
    for product, items in found.items():
        newest = max(v for v, _ in items)
        out += [(p, product, f"{v[0]}.{v[1]}") for v, p in items if v < newest]
    return out


def scan_spot(spot, an=None, measure=True):
    """알려진 위치 하나를 검사: {'spot', 'targets': [(경로, 크기)], 'size'}.
    measure: True 면 크기를 잰다, False 면 재지 않는다, "roots" 면 이미 훑은 범위 안일 때만 잰다."""
    targets = []
    for p in spot.existing():
        if spot.children:
            if os.path.isdir(p):
                targets += junk_children(p, spot.days, spot.skip, an)
        elif measure is True or (measure == "roots" and an is not None and an.root_of(p)):
            size = an.size_of(p) if an is not None else None
            targets.append((p, path_size(p) if size is None else size))
        else:
            targets.append((p, 0))
    return {"spot": spot, "targets": targets, "size": sum(s for _, s in targets)}


# ───────────────────────── 디스크 훑기 ─────────────────────────

class _Frame:
    """훑는 중인 폴더 하나. newest 는 끝나면 '안쪽 전체'에서 가장 최근 수정 시각이 된다."""
    __slots__ = ("path", "depth", "parent", "scope", "size", "own", "files", "newest", "art", "repo")

    def __init__(self, path, depth, parent, scope):
        self.path, self.depth, self.parent, self.scope = path, depth, parent, scope
        self.size = self.own = self.files = 0
        self.newest = 0.0
        self.art = None
        self.repo = parent.repo if parent is not None else False


class Analyzer:
    """폴더별 용량 기록 (record_min 이상인 폴더만)."""

    def __init__(self, record_min=MB, big_min=GB):
        self.record_min, self.big_min = record_min, big_min
        self.dirs = {}                     # key -> (경로, 크기, 바로 있는 파일 크기, 파일 수, 깊이, 부모 key)
        self.children = defaultdict(list)
        self.big = []                      # (경로, 크기, 수정 시각)
        self.roots = []
        self.errors = 0
        self.total = 0

    def dir_done(self, fr):
        if fr.size >= self.record_min or fr.depth <= 1:
            key = _norm(fr.path)
            pkey = _norm(fr.parent.path) if fr.parent else None
            self.dirs[key] = (fr.path, fr.size, fr.own, fr.files, fr.depth, pkey)
            if pkey:
                self.children[pkey].append(key)

    def size_of(self, path):
        """기록된 폴더면 크기, 훑은 범위 안인데 기록이 없으면 None (작아서 기록 안 함)."""
        rec = self.dirs.get(_norm(path))
        return rec[1] if rec else None

    def root_of(self, path):
        k = _norm(path)
        return next((r for r in self.roots if _under(k, r)), None)


# 빌드 산출물: 폴더 이름 -> 같은 프로젝트 폴더에 있어야 하는 표시 파일 (None 이면 조건 없음)
GRADLE = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
DOTNET = ("*.csproj", "*.fsproj", "*.vbproj")
ARTIFACTS = {
    "node_modules": ("package.json",),
    ".next": ("package.json",), ".nuxt": ("package.json",), ".parcel-cache": ("package.json",),
    ".turbo": ("package.json",), ".svelte-kit": ("package.json",), ".angular": ("angular.json",),
    "target": ("Cargo.toml", "pom.xml"),
    "build": GRADLE + ("pubspec.yaml",),
    ".gradle": GRADLE, ".cxx": GRADLE, ".externalNativeBuild": GRADLE,
    ".dart_tool": ("pubspec.yaml",),
    "Pods": ("Podfile",),
    "obj": DOTNET, "bin": DOTNET,
    "__pycache__": None, ".pytest_cache": None, ".mypy_cache": None,
    ".ruff_cache": None, ".tox": None, ".nox": None,
}
VENV_NAMES = {".venv", "venv", "env"}
VENV_MARKERS = ("requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.py", "Pipfile", "environment.yml")
SKIP_DIRS = {"appdata", "library", "application data", "windows", "program files", "program files (x86)",
             "programdata", "system volume information", "recovery", "snap", "site-packages",
             "onedrivetemp", "msocache", "windowsapps", "node_modules"}
# 이 파일·폴더가 있는 폴더는 설치된 프로그램(파이썬 가상환경, conda)이라 안쪽에서 사용자 파일을 찾지 않는다
INSTALL_MARKERS = ("conda-meta", "pyvenv.cfg")
BUNDLE_EXT = (".app", ".photoslibrary", ".framework", ".xcodeproj", ".bundle", ".musiclibrary", ".tvlibrary")

# 해석(CAE) 프로그램 파일
ABAQUS_RESTART = {".res", ".mdl", ".stt", ".prt", ".abq", ".pac", ".sel", ".023"}
ABAQUS_MARK = {".sta", ".odb"}
ANSYS_SCRATCH = {".esav", ".emat", ".full", ".osav", ".page", ".rdb", ".ldhi"}
ANSYS_RESULTS = {".rst", ".rth", ".rmg", ".rfl"}
FEA_EXTS = ABAQUS_RESTART | ABAQUS_MARK | ANSYS_SCRATCH | ANSYS_RESULTS | {".sim", ".lck", ".lock", ".rec", ".cae"}
_ANSYS_R = re.compile(r"^\.r\d{3}$")
_HM_CMD = re.compile(r"^command\d*\.tcl$")
_RPY_OLD = re.compile(r"^abaqus\.rpy\.\d+$")


def _has_marker(m, names):
    if m.startswith("*"):
        return any(n.endswith(m[1:]) for n in names)
    return m in names


def artifact_kind(name, names, path):
    """빌드 산출물(다시 만들 수 있는 폴더)이면 그 이름, 아니면 None."""
    if name in ARTIFACTS:
        markers = ARTIFACTS[name]
        if markers is None or any(_has_marker(m, names) for m in markers):
            return name
    if name.startswith("cmake-build-") and "CMakeLists.txt" in names:
        return name
    if (name in VENV_NAMES and any(m in names for m in VENV_MARKERS)
            and os.path.isfile(os.path.join(path, "pyvenv.cfg"))):
        return name
    return None


class Finder:
    """사용자 폴더에서 큰 파일, 중복 후보, 빌드 산출물, 해석 파일을 모은다."""

    def __init__(self, roots, min_large, want_dupes):
        self.roots = {_norm(r) for r in roots}
        self.root_parents = {os.path.dirname(r) for r in self.roots}
        self.min_large, self.want_dupes = min_large, want_dupes
        self.large, self.artifacts = [], []
        self._arts = []
        self.pool = defaultdict(list)
        self.fea = {}

    def classify(self, e, fr, names):
        """하위 폴더를 (scope, 빌드 산출물 정보) 로 분류. scope 2 = 사용자 파일을 찾지 않는 곳."""
        name = e.name
        kind = artifact_kind(name, names, e.path)
        if kind:
            return 2, {"kind": kind, "project": fr.path}
        low = name.lower()
        if low.startswith((".", "$")) or low in SKIP_DIRS or low.endswith(BUNDLE_EXT):
            return 2, None
        if low == "mod" and os.path.basename(fr.path).lower() == "pkg":
            return 2, None  # Go 모듈 캐시 (go/pkg/mod)
        return 1, None

    def file(self, e, st, size, fr):
        if size >= self.min_large:
            self.large.append({"path": e.path, "size": size, "used": max(st.st_mtime, st.st_atime)})
        if self.want_dupes and size >= MB and not fr.repo:  # 코드 저장소 안의 파일은 중복이어도 필요할 수 있음
            self.pool[size].append((e.path, st.st_mtime))
        low = e.name.lower()
        stem, ext = os.path.splitext(low)
        if ext in FEA_EXTS or (ext and _ANSYS_R.match(ext)):
            g = self.fea.setdefault((_norm(fr.path), stem), {"dir": fr.path, "stem": stem, "files": {}, "list": []})
            g["files"][ext] = (e.path, size, st.st_mtime)
        elif low.startswith("d3dump") or low == "runrsf":
            self._multi(fr, "#lsdyna", e.path, size, st)
        elif _RPY_OLD.match(low) or low == "abaqus_acis.log":
            self._multi(fr, "#cae", e.path, size, st)
        elif _HM_CMD.match(low) and size >= 10 * MB:
            self._multi(fr, "#hm", e.path, size, st)

    def _multi(self, fr, stem, path, size, st):
        g = self.fea.setdefault((_norm(fr.path), stem), {"dir": fr.path, "stem": stem, "files": {}, "list": []})
        g["list"].append((path, size, st.st_mtime))

    def artifact_done(self, fr):
        info = dict(fr.art)
        info.update(path=fr.path, size=fr.size)
        self._arts.append((info, fr.parent))

    def finish(self):
        """훑기가 끝난 뒤: 프로젝트 폴더 안쪽 전체(소스·빌드 포함)에서 가장 최근에 바뀐 시각을 '마지막 작업'으로."""
        for info, proj in self._arts:
            info["touched"] = (proj.newest if proj is not None else 0) or _mtime(info["project"])
            self.artifacts.append(info)
        self._arts = []


def walk(tasks, an=None, fd=None, devs=None, skip=()):
    """tasks = [(시작 폴더, scope)]. scope 0: 용량만 기록, 1: 사용자 파일도 찾기.
    링크·정션은 따라가지 않고, POSIX 에서는 devs 에 없는 다른 드라이브로 넘어가지 않는다."""
    prog = Progress()
    count = 0
    skip = {_norm(s) for s in skip}
    seen_inodes = set()
    for root, scope in tasks:
        try:
            st0 = os.stat(root)
        except OSError:
            continue
        allowed = None if IS_WIN else (set(devs) if devs else {st0.st_dev})
        if an is not None:
            an.roots.append(_norm(root))
        stack = [(_Frame(str(root), 0, None, scope), False)]
        while stack:
            fr, done = stack.pop()
            if done:
                if an is not None:
                    an.dir_done(fr)
                if fd is not None and fr.art:
                    fd.artifact_done(fr)
                if fr.parent:
                    fr.parent.size += fr.size
                    fr.parent.files += fr.files
                    if fr.newest > fr.parent.newest:
                        fr.parent.newest = fr.newest
                elif an is not None:
                    an.total += fr.size
                continue
            stack.append((fr, True))
            try:
                with os.scandir(fr.path) as it:
                    entries = list(it)
            except OSError:
                if an is not None:
                    an.errors += 1
                continue
            names = None
            if fd is not None and fr.scope == 1:
                names = {x.name for x in entries}
                if ".git" in names and _norm(fr.path) not in fd.roots:
                    fr.repo = True
                if any(m in names for m in INSTALL_MARKERS) and _norm(fr.path) not in fd.roots:
                    fr.scope = 2
            subdirs = []
            newest = 0.0
            for e in entries:
                try:
                    st = e.stat(follow_symlinks=False)
                    isdir = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if isdir or _is_dir_link(st):
                    if _is_dir_link(st) or (allowed is not None and st.st_dev not in allowed):
                        continue
                    subdirs.append(e)
                    continue
                if e.is_symlink():
                    continue
                if not IS_WIN and st.st_nlink > 1:
                    k = (st.st_dev, st.st_ino)
                    if k in seen_inodes:
                        continue
                    seen_inodes.add(k)
                size = disk_bytes(st)
                fr.size += size
                fr.own += size
                fr.files += 1
                if st.st_mtime > newest:
                    newest = st.st_mtime
                count += 1
                if an is not None and size >= an.big_min:
                    an.big.append((e.path, size, st.st_mtime))
                if fd is not None and fr.scope == 1:
                    fd.file(e, st, size, fr)
                if count % 3000 == 0:
                    prog.show(f"파일 {count:,}개 확인 중 · {short(fr.path, 50)}")
            fr.newest = newest
            check_root = fd is not None and fr.scope == 0 and _norm(fr.path) in fd.root_parents
            for e in subdirs:
                if skip and _norm(e.path) in skip:
                    continue
                cscope, art = fr.scope, None
                if check_root and _norm(e.path) in fd.roots:
                    cscope = 1
                elif fd is not None and fr.scope == 1:
                    cscope, art = fd.classify(e, fr, names)
                ch = _Frame(e.path, fr.depth + 1, fr, cscope)
                ch.art = art
                stack.append((ch, False))
    prog.done()
    if fd is not None:
        fd.finish()
    return count


def _walk_limits(extra_roots=()):
    """전체 검사 때 넘어가도 되는 드라이브(devs)와 건너뛸 폴더(skip)."""
    if IS_WIN:
        return None, ()
    devs = set()
    for p in ["/", str(HOME)] + list(extra_roots) + ([DATA_PREFIX] if IS_MAC else []):
        try:
            devs.add(os.stat(p).st_dev)
        except OSError:
            pass
    if IS_MAC:
        skip = ("/System/Volumes", "/Volumes", "/dev", "/net", "/home", "/private/var/vm")
    else:
        skip = ("/proc", "/sys", "/dev", "/run", "/snap", "/mnt", "/media", "/tmp", "/var/tmp")
    return devs, skip


# ───────────────────────── 사용자 파일 분석 ─────────────────────────

KIND = [
    ("설치 파일", {".exe", ".msi", ".msix", ".appx", ".pkg", ".dmg", ".deb", ".rpm", ".apk", ".appimage"}),
    ("압축 파일", {".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".xz", ".bz2", ".alz", ".egg"}),
    ("디스크 이미지", {".iso", ".img"}),
    ("가상 디스크", {".vhd", ".vhdx", ".vmdk", ".vdi", ".qcow2", ".raw"}),
    ("동영상", {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".ts", ".mts"}),
    ("사진", {".jpg", ".jpeg", ".png", ".heic", ".gif", ".bmp", ".cr2", ".nef", ".arw", ".dng"}),
    ("음악", {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg"}),
    ("문서", {".pdf", ".hwp", ".hwpx", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv"}),
    ("해석 결과", {".odb", ".rst", ".rth", ".h3d", ".op2", ".fil", ".d3plot"}),
    ("해석 모델", {".cae", ".inp", ".hm", ".fem", ".k", ".bdf", ".nas", ".cdb"}),
    ("CAD", {".step", ".stp", ".igs", ".iges", ".stl", ".x_t", ".sldprt", ".sldasm", ".catpart", ".3dm"}),
    ("백업/덤프", {".bak", ".dmp", ".dump", ".old", ".tmp"}),
    ("로그", {".log"}),
    ("Outlook 메일 (지우지 마세요)", {".pst", ".ost"}),
]


def kind_of(path):
    ext = os.path.splitext(str(path))[1].lower()
    for name, exts in KIND:
        if ext in exts:
            return name
    return "폴더" if os.path.isdir(str(path)) else "파일"


def _hash(path, limit=None):
    h = hashlib.blake2b(digest_size=16)
    try:
        st = os.stat(path)
        with open(path, "rb") as f:
            if limit:
                h.update(f.read(limit))
            else:
                for chunk in iter(lambda: f.read(MB), b""):
                    h.update(chunk)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))  # 검사 때문에 '마지막 사용일'이 바뀌지 않게
    except OSError:
        return None
    return h.hexdigest()


def _hardlinked(path):
    """다른 이름(하드 링크)이 더 있는 파일이면 True. 이런 파일은 하나를 치워도 공간이 늘지 않는다.
    (Windows 의 scandir 은 링크 수를 알려 주지 않아서 os.stat 으로 다시 확인)"""
    try:
        return os.stat(path, follow_symlinks=False).st_nlink > 1
    except OSError:
        return True


def find_dupes(pool, exclude=()):
    prog = Progress()
    groups = []
    todo = [(s, fs) for s, fs in pool.items() if len(fs) > 1]
    for i, (size, files) in enumerate(sorted(todo, key=lambda x: -x[0]), 1):
        files = [f for f in files if _norm(f[0]) not in exclude]
        if len(files) < 2:
            continue
        files = [f for f in files if not _hardlinked(f[0])]
        if len(files) < 2:
            continue
        prog.show(f"중복 파일 확인 중 {i}/{len(todo)}")
        quick = defaultdict(list)
        for p, m in files:
            quick[_hash(p, 65536)].append((p, m))
        for k, fs in quick.items():
            if k is None or len(fs) < 2:
                continue
            full = defaultdict(list)
            for p, m in fs:
                full[_hash(p)].append((p, m))
            for k2, same in full.items():
                if k2 is not None and len(same) > 1:
                    same.sort(key=lambda x: (x[1], len(x[0])))  # 가장 오래된 것을 원본으로 남김
                    groups.append({"size": size, "keep": same[0][0], "extra": [p for p, _ in same[1:]]})
    prog.done()
    return sorted(groups, key=lambda g: -g["size"] * len(g["extra"]))


def old_entries(folder, days, skip=()):
    """folder 바로 아래 항목 중 days 일 넘게 손대지 않은 것."""
    out = []
    cutoff = time.time() - days * DAY
    skip = {_norm(s) for s in skip}
    try:
        with os.scandir(str(folder)) as it:
            entries = list(it)
    except OSError:
        return out
    for e in entries:
        try:
            if e.is_symlink() or e.name.startswith((".", "~$")) or e.name.lower() == "desktop.ini":
                continue
            if _norm(e.path) in skip:
                continue
            st = e.stat(follow_symlinks=False)
            if _is_dir_link(st):
                continue
            if e.is_dir(follow_symlinks=False):
                size, _, newest = scan_tree(e.path)
                used = max(newest, st.st_mtime)
            else:
                size, used = disk_bytes(st), max(st.st_mtime, st.st_atime)
            if used > cutoff or size == 0:
                continue
            out.append({"path": e.path, "size": size, "used": used, "kind": kind_of(e.path)})
        except OSError:
            pass
    return sorted(out, key=lambda x: -x["size"])


def _read_head(path, n=1024, tail=False):
    try:
        with open(path, "rb") as f:
            if tail:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - n))
            return f.read(n).decode("latin-1", errors="replace")
    except OSError:
        return ""


def _sta_status(info):
    if not info:
        return None
    t = _read_head(info[0], 4096, tail=True).upper()
    if "COMPLETED SUCCESSFULLY" in t:
        return "done"
    if "NOT BEEN COMPLETED" in t or "ERROR" in t:
        return "failed"
    return None


def _is_abaqus_odb(info):
    """LibreOffice Base 도 .odb 를 쓴다 (ZIP 파일). ZIP 이 아니면 Abaqus 결과 파일로 본다."""
    return not _read_head(info[0], 4).startswith("PK")


def _abaqus_job(files):
    """같은 이름의 파일 묶음이 Abaqus 작업인지: .sta 가 있으면 그 내용으로, 없으면 .odb 로 판단."""
    if ".sta" in files:
        return _is_abaqus_sta(files[".sta"])
    return ".odb" in files and _is_abaqus_odb(files[".odb"])


def _is_abaqus_sta(info):
    if info[1] == 0:
        return True
    head = _read_head(info[0], 2048).lower()
    return "abaqus" in head or "summary of job information" in head


def _is_hm_cmd(path):
    for line in _read_head(path, 1024).splitlines():
        if line.strip():
            return line.lstrip().startswith("*")
    return False


def fea_candidates(fd, days):
    """오래된 해석 작업의 재시작·임시 파일을 폴더별로 모은다. 결과(.odb .rst)·입력·모델은 넣지 않는다."""
    now = time.time()
    cutoff = now - days * DAY
    by_dir = {}
    for (dk, stem), g in fd.fea.items():
        files, lst = g["files"], g["list"]
        times = [m for _, _, m in files.values()] + [m for _, _, m in lst]
        if not times:
            continue
        lock = files.get(".lck") or files.get(".lock")
        if lock and now - lock[2] < DAY:
            continue                      # 지금 계산 중일 수 있음
        if max(times) > cutoff:
            continue                      # 최근에 작업한 것
        targets, solver, status, is_job = [], None, None, False
        if stem == "#lsdyna":
            names = [n.lower() for n in _listdir(g["dir"])]
            if any(n.startswith(("d3plot", "d3hsp", "messag")) for n in names):
                targets, solver = [(p, s) for p, s, _ in lst], "LS-DYNA"
        elif stem == "#cae":              # abaqus.rpy.1 같은 예전 기록 파일 (이름이 Abaqus 전용)
            targets, solver = [(p, s) for p, s, _ in lst], "Abaqus/CAE"
        elif stem == "#hm":
            targets, solver = [(p, s) for p, s, _ in lst if _is_hm_cmd(p)], "HyperMesh"
        else:
            if ".rec" in files and ".cae" in files:   # 모델(.cae)의 오래된 복구 파일
                targets.append(files[".rec"][:2])
                solver = "Abaqus/CAE"
            if _abaqus_job(files):
                is_job = True
                targets += [files[x][:2] for x in files if x in ABAQUS_RESTART]
                if ".sim" in files and ".odb" in files:
                    targets.append(files[".sim"][:2])
                solver, status = "Abaqus", _sta_status(files.get(".sta"))
            elif ANSYS_RESULTS & files.keys():
                targets += [files[x][:2] for x in files if x in ANSYS_SCRATCH or _ANSYS_R.match(x)]
                solver = "Ansys"
        targets = [(p, s) for p, s in targets if s > 0]
        if not targets:
            continue
        d = by_dir.setdefault(dk, {"dir": g["dir"], "targets": [], "size": 0, "jobs": 0, "done": 0,
                                   "failed": 0, "solvers": set(), "newest": 0})
        d["targets"] += targets
        d["size"] += sum(s for _, s in targets)
        d["solvers"].add(solver)
        d["newest"] = max(d["newest"], max(times))
        if is_job:
            d["jobs"] += 1
            d["done"] += status == "done"
            d["failed"] += status == "failed"
    return sorted(by_dir.values(), key=lambda d: -d["size"])


# ───────────────────────── 검사 ─────────────────────────

def _dedupe_roots(roots):
    out = []
    for r in sorted({_norm(x): x for x in roots}.items(), key=lambda kv: len(kv[0])):
        if not any(_under(r[0], _norm(o)) for o in out):
            out.append(r[1])
    return out


def docker_info():
    if not shutil.which("docker"):
        return None
    rc, out = _run(["docker", "system", "df", "--format", "{{json .}}"], timeout=30, enc="utf-8")
    if rc != 0:
        return None
    total = 0
    for line in out.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        total += parse_size(str(row.get("Reclaimable", "")))
    return {"reclaimable": total}


_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
          "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4}


def parse_size(s):
    m = re.match(r"\s*([\d.]+)\s*([kmgt]?i?b)\b", s, re.I)
    if not m:
        return 0
    try:
        return int(float(m.group(1)) * _UNITS[m.group(2).lower()])
    except (ValueError, KeyError):
        return 0


def _root_files():
    """C:\\ 바로 아래 hiberfil.sys·pagefile.sys 크기 (잠긴 파일이라도 목록에서 크기를 읽는다)."""
    out = {}
    if not IS_WIN:
        return out
    try:
        with os.scandir(str(P["sysdrive"])) as it:
            for e in it:
                if e.name.lower() in ("hiberfil.sys", "pagefile.sys", "swapfile.sys"):
                    try:
                        out[e.name.lower()] = e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
    except OSError:
        pass
    return out


def os_trash():
    """macOS·Linux 휴지통 [(지울 경로, 크기)]."""
    if IS_WIN:
        return []
    if IS_MAC:
        return junk_children(HOME / ".Trash")
    base = P["share"] / "Trash"
    return junk_children(base / "files") + junk_children(base / "info")


def run_scan(opts, full=True):
    """검사 (아무것도 지우지 않음). full=True 면 시스템 드라이브 전체의 용량도 분석한다."""
    t0 = time.time()
    extra = [os.path.abspath(os.path.expanduser(p)) for p in (opts.path or [])]
    user_roots = [str(HOME)] + extra
    if IS_WIN and os.path.isdir(os.path.join(str(P["sysdrive"]), "temp")):
        user_roots.append(os.path.join(str(P["sysdrive"]), "temp"))
    user_roots = _dedupe_roots(user_roots)
    an = Analyzer()
    fd = Finder(user_roots, opts.min_size * MB, not opts.no_dupes)
    if full:
        sysroot = system_root()
        devs, skip = _walk_limits(extra)
        nskip = [_norm(x) for x in skip]
        tasks = [(sysroot, 1 if _norm(sysroot) in fd.roots else 0)]
        for u in user_roots:  # 전체 훑기에 들어가지 않는 사용자 폴더는 따로 훑는다
            nu = _norm(u)
            if not any(_under(nu, _norm(t)) for t, _ in tasks) or any(_under(nu, x) for x in nskip):
                tasks.append((u, 1))
    else:
        tasks = [(u, 1) for u in user_roots]
        devs, skip = None, ()
    print(dim("  검사 중입니다. 파일이 많으면 몇 분 걸릴 수 있습니다…"))
    nfiles = walk(tasks, an, fd, devs, skip)

    prog = Progress()
    prog.show("알려진 캐시·시스템 폴더 확인 중…", True)
    spots, seen = [], set()
    cat = catalog()
    ide = old_ide_dirs()
    if ide:
        cat.append(Spot("ide_old", "예전 버전 IDE 폴더 (Android Studio·IntelliJ 등)", [p for p, _, _ in ide],
                        kind="dev", children=False, note="업데이트 후 남은 예전 버전의 설정·캐시"))
    for s in cat:
        measure = True if (full or s.kind in ("junk", "dev", "review") or s.key == "hiberfil") else "roots"
        r = scan_spot(s, an if an.roots else None, measure)
        r["targets"] = [(p, z) for p, z in r["targets"] if _norm(p) not in seen]
        seen.update(_norm(p) for p, _ in r["targets"])
        r["size"] = sum(z for _, z in r["targets"])
        spots.append(r)
    prog.done()

    fea = fea_candidates(fd, opts.days)
    fea_paths = {_norm(p) for d in fea for p, _ in d["targets"]}
    stale_cut = time.time() - opts.days * DAY
    ud = user_dirs()
    kakao_dir = ud["documents"] / "카카오톡 받은 파일"
    downloads = old_entries(ud["downloads"], opts.download_days)
    kakao = old_entries(kakao_dir, opts.download_days) if kakao_dir.is_dir() else []
    shown = fea_paths | {_norm(x["path"]) for x in downloads + kakao}
    large = [x for x in fd.large if _norm(x["path"]) not in shown and not _hardlinked(x["path"])]
    dupes = find_dupes(fd.pool, fea_paths) if not opts.no_dupes else []
    r = {
        "full": full, "an": an, "fd": fd, "files": nfiles, "spots": spots,
        "drives": drives(),
        "stale": sorted([a for a in fd.artifacts if a["touched"] < stale_cut and a["size"] > 0],
                        key=lambda a: -a["size"]),
        "fresh": [a for a in fd.artifacts if a["touched"] >= stale_cut],
        "fea": fea,
        "large": sorted(large, key=lambda x: -x["size"]),
        "downloads": downloads, "kakao": kakao, "kakao_dir": kakao_dir,
        "dupes": dupes,
        "recycle": recycle_bin_info() if (IS_WIN and not SANDBOX) else (None, None),
        "trash": os_trash(),
        "docker": None if SANDBOX else docker_info(),
        "rootfiles": _root_files(),
        "pending": reboot_pending(),
        "admin": is_admin(),
        "shadow": shadow_info() if (IS_WIN and full and is_admin() and not SANDBOX) else (0, 0),
        "ram": ram_total(),
    }
    r["took"] = time.time() - t0
    global _LAST_SCAN
    _LAST_SCAN = (_scan_key(opts, full), time.time(), r)
    return r


def _scan_key(opts, full):
    return (tuple(opts.path or ()), opts.min_size, opts.days, opts.download_days, opts.no_dupes, full)


def get_scan(opts, full):
    """같은 실행 안에서 15분 안에 한 검사는 다시 하지 않는다 (전체 검사는 빠른 검사를 대신할 수 있음)."""
    if _LAST_SCAN:
        key, when, r = _LAST_SCAN
        if time.time() - when < 900 and (key == _scan_key(opts, full) or (not full and key == _scan_key(opts, True))):
            print(dim("  조금 전에 한 검사 결과를 씁니다."))
            return r
    return run_scan(opts, full)


def spots_of(r, *kinds, min_size=1):
    return sorted([s for s in r["spots"] if s["spot"].kind in kinds and s["size"] >= min_size],
                  key=lambda s: -s["size"])


# ───────────────────────── 보고서 ─────────────────────────

USER_DIR_LABEL = {"desktop": "바탕 화면", "documents": "문서", "downloads": "다운로드",
                  "pictures": "사진", "music": "음악", "videos": "동영상"}
KIND_TAG = {"junk": ("지워도 됨", green), "dev": ("다시 받을 수 있음", green), "review": ("확인 후 정리", yellow),
            "info": ("직접 판단", yellow), "system": ("시스템 정리", cyan), "keep": ("건드리지 마세요", red),
            "user": ("확인 후 정리", yellow)}


class Labeler:
    """경로가 무엇인지 알려 준다: label(경로) -> (이름, 종류, 안내) 또는 None."""

    def __init__(self, r):
        self.exact = {}
        self.known = []  # (경로, 이름, 종류, 그 안에서 정리할 수 있는 크기)
        for s in r["spots"]:
            sp = s["spot"]
            for p in sp.existing():
                k = _norm(p)
                self.exact.setdefault(k, (sp.label, sp.kind, sp.note))
                if sp.kind != "keep":
                    size = sum(z for t, z in s["targets"] if _under(_norm(t), k))
                    if size:
                        self.known.append((k, sp.label, sp.kind, size))
        for k, v in user_dirs().items():
            self.exact.setdefault(_norm(v), (USER_DIR_LABEL[k] + " 폴더", "user", ""))
        self.fea_dirs = {_norm(d["dir"]) for d in r["fea"]}
        self.art = {_norm(a["path"]): a for a in r["stale"]}
        self.pf = {_norm(P[k]) for k in ("pf", "pf86") if k in P}
        if IS_MAC:
            self.pf.add(_norm("/Applications"))

    def __call__(self, path, is_file=False):
        k = _norm(path)
        if k in self.exact:
            return self.exact[k]
        parent, name = os.path.dirname(k), os.path.basename(str(path))
        if parent in self.pf:
            return (f"설치된 프로그램: {name}", "info", "필요 없으면 '안 쓰는 앱 정리'에서 제거")
        if k in self.fea_dirs:
            return ("해석 작업 폴더", "user", "재시작 파일은 '해석 파일 정리'에서 정리 가능")
        if k in self.art:
            return (f"오래된 프로젝트의 {self.art[k]['kind']}", "dev", "다시 만들 수 있는 빌드 산출물")
        low = name.lower()
        if low == "node_modules":
            return ("Node.js 라이브러리", "dev", "npm install 로 다시 생김")
        if low == ".git":
            return ("Git 저장소 기록", "keep", "")
        if "steamapps" in k and os.path.basename(parent) == "common":
            return (f"게임: {name}", "info", "Steam 에서 안 하는 게임 제거")
        if is_file:
            kind = kind_of(path)
            if kind not in ("파일", "폴더"):
                return (kind, "user", "")
        return None

    def inside(self, path, limit=2):
        """이 폴더 안에 있는 알려진 캐시 등 [(이름, 종류, 크기)], 큰 순서."""
        k = _norm(path)
        agg = defaultdict(int)
        for sk, name, kind, size in self.known:
            if sk != k and _under(sk, k):
                agg[(name, kind)] += size
        items = sorted(((n, kd, z) for (n, kd), z in agg.items()), key=lambda x: -x[2])
        return [x for x in items if x[2] >= 50 * MB][:limit]

    def describe(self, path, is_file=False):
        """한 줄 설명 (색 포함). 모르면 빈 문자열."""
        info = self(path, is_file)
        if info:
            bits = [_tag(info[1]), info[0]] + ([dim(info[2])] if info[2] else [])
            return " ".join(b for b in bits if b)
        inner = self.inside(path)
        if inner:
            return dim("포함: ") + ", ".join(f"{n} {human(z)} {_tag(kd)}" for n, kd, z in inner)
        return ""


make_labeler = Labeler


def _containers():
    c = {_norm(HOME), _norm(HOME.parent)}
    c.update(_norm(v) for v in user_dirs().values())
    if IS_WIN:
        c.update(_norm(P[k]) for k in ("sysdrive", "local", "roaming", "locallow", "pf", "pf86", "programdata"))
        c.add(_norm(HOME / "AppData"))
    else:
        c.update(_norm(x) for x in ("/", "/Users", "/home", "/Applications", "/usr", "/var", "/opt", "/Library",
                                    "/System", "/private", "/private/var", "/usr/local", "/usr/share",
                                    "/usr/lib", "/var/lib", DATA_PREFIX))
        c.update(_norm(x) for x in (P["cache"], P["share"], P["config"], HOME / ".local", P["lib"],
                                    P["lib"] / "Application Support", P["lib"] / "Containers",
                                    P["lib"] / "Caches", P["lib"] / "Developer"))
    for _, root, _ in drives():
        c.add(_norm(root))
    return c


def hotspots(an, label, min_size=GB, limit=15):
    """공간을 많이 차지하는 곳을 위에서부터 찾아 내려간다:
    '모음 폴더'(사용자 폴더, AppData 등)는 안으로 들어가고, 한 하위 폴더가 70% 이상이면 그쪽으로 좁힌다."""
    cont = _containers()
    big_by_parent = defaultdict(int)
    for p, s, _ in an.big:
        big_by_parent[_norm(os.path.dirname(p))] += s
    out = []

    def visit(key):
        rec = an.dirs.get(key)
        if not rec:
            return
        path, size, own = rec[0], rec[1], rec[2]
        info = label(path)
        kids = sorted(an.children.get(key, ()), key=lambda k: -an.dirs[k][1])
        if key in cont:
            for k in kids:
                if an.dirs[k][1] >= min_size:
                    visit(k)
            rest = own - big_by_parent[key]
            if rest >= min_size:
                name = info[0] if info else os.path.basename(path.rstrip("\\/")) or path
                out.append((path, rest, (f"{name}에 바로 있는 파일들", info[1] if info else "user", ""), True))
            return
        if info and info[1] != "user":
            out.append((path, size, info, False))
            return
        if kids:
            top = an.dirs[kids[0]][1]
            if top >= 0.7 * size and top >= min_size:
                visit(kids[0])
                return
        out.append((path, size, info, False))

    for rk in an.roots:
        visit(rk)
    for p, s, _ in an.big:
        if _norm(os.path.dirname(p)) in cont and s >= min_size:
            out.append((p, s, label(p, True), False))
    out.sort(key=lambda x: -x[1])
    return out[:limit]


def _info_text(info):
    name, kind, note = info
    return " ".join(b for b in (_tag(kind), name, dim(note) if note else "") if b)


def _tag(kind):
    t, color = KIND_TAG.get(kind, ("", dim))
    return color(f"[{t}]") if t else ""


def _list(items, limit, fmt):
    for x in items[:limit]:
        print(fmt(x))
    if len(items) > limit:
        print(dim(f"     … 외 {len(items) - limit}개"))


def _group_kinds(entries):
    g = defaultdict(list)
    for x in entries:
        g[x["kind"]].append(x)
    return sorted(g.items(), key=lambda kv: -sum(x["size"] for x in kv[1]))


def print_report(r, opts, limit=10):
    totals = {}
    an = r["an"]
    label = make_labeler(r)

    header("드라이브")
    for name, root, du in r["drives"]:
        used = du.total - du.free
        pct = du.free * 100 // du.total
        warn = red("  ← 거의 가득 찼어요!") if pct < 10 else (yellow("  ← 여유가 적어요") if pct < 20 else "")
        print(f"  {name:<6} {bar(used, du.total, 20)} {human(du.total)} 중 {human(du.free)} 남음 ({pct}%){warn}")
    tight = [d for d in r["drives"] if d[2].free * 100 // d[2].total < 15]
    roomy = [d for d in r["drives"] if d[2].free > 100 * GB and d not in tight]
    if IS_WIN and tight and roomy:
        print(dim(f"  → {tight[0][0]} 는 꽉 찼고 {roomy[0][0]} 는 여유가 있어요. 큰 사진·동영상·해석 결과는 "
                  f"{roomy[0][0]} 로 옮겨도 됩니다."))

    hot = []
    if r["full"] and an.roots:
        root_key = an.roots[0]
        rec = an.dirs.get(root_key)
        header(f"{short(rec[0]) if rec else ''} 에서 공간을 차지하는 곳 (맨 위 폴더)")
        if rec:
            kids = sorted(an.children.get(root_key, ()), key=lambda k: -an.dirs[k][1])
            for k in [k for k in kids if an.dirs[k][1] > 0][:8]:
                p, s = an.dirs[k][0], an.dirs[k][1]
                info = label(p)
                print(f"  {human(s):>9}  {os.path.basename(p) or p}" + (dim(f"  — {info[0]}") if info else ""))
            if rec[2] >= GB:
                print(f"  {human(rec[2]):>9}  (맨 위에 있는 파일들: pagefile.sys, hiberfil.sys 등)")
            du = next((d[2] for d in r["drives"] if _norm(d[1]) == root_key), None)
            if du:
                used = du.total - du.free
                gap = used - rec[1]
                if gap > 2 * GB:
                    why = ("권한이 없는 시스템 폴더, 복원 지점 등" if IS_WIN
                           else "권한이 없는 폴더, 다른 사용자, 시스템 스냅숏 등")
                    print(dim(f"  {human(gap):>9}  확인하지 못한 공간 ({why}"
                              + (" → 관리자 권한으로 실행하면 더 정확해요)" if not r["admin"] else ")")))
                elif gap < -2 * GB and IS_WIN:
                    print(dim("  (Windows 폴더는 같은 파일이 여러 곳에 연결돼 있어 실제보다 크게 계산됩니다)"))

        hot = hotspots(an, label)
        if len(hot) < 8:  # 큰 곳이 별로 없으면 기준을 낮춰서 다시
            hot = hotspots(an, label, min_size=256 * MB)
        header("공간을 많이 차지하는 곳 TOP 15  (무엇인지, 어떻게 하면 되는지)")
        for path, size, info, _ in hot:
            print(f"  {human(size):>9}  {short(path, 52)}")
            desc = _info_text(info) if info else label.describe(path, os.path.isfile(path))
            if desc:
                print("             " + desc)
        print(dim("  더 자세히 보려면: 메뉴 3번 '폴더별 용량 직접 보기' (python atuo.py analyze)"))

    sysitems = spots_of(r, "system", min_size=100 * MB)
    if IS_WIN:
        header("Windows 시스템 영역 (시스템 정리에서 정리, 관리자 권한 필요)")
        rf = r["rootfiles"]
        if rf.get("hiberfil.sys"):
            ram = r["ram"]
            print(f"  {human(rf['hiberfil.sys']):>9}  최대 절전 파일 (hiberfil.sys)"
                  + dim(f"  — 메모리 {human(ram)} 의 약 {rf['hiberfil.sys'] * 100 // ram}%" if ram else "")
                  + dim("  → 줄이거나 끌 수 있음"))
        if rf.get("pagefile.sys"):
            print(f"  {human(rf['pagefile.sys']):>9}  가상 메모리 (pagefile.sys)" + dim("  — Windows 가 관리, 건드리지 마세요"))
        for s in sysitems:
            if s["spot"].key in ("hiberfil", "restore"):
                continue
            print(f"  {human(s['size']):>9}  {s['spot'].label}" + (dim(f"  — {s['spot'].note}") if s["spot"].note else ""))
        if r["shadow"][0]:
            print(f"  {human(r['shadow'][0]):>9}  시스템 복원 지점 {r['shadow'][1]}개" + dim("  — 오래된 것은 정리 가능"))
        if not r["admin"]:
            print(dim("  (일부 시스템 폴더와 복원 지점은 관리자 권한으로 실행해야 크기를 알 수 있어요)"))
        if r["pending"]:
            print(yellow("  업데이트 설치를 끝내려면 재시작이 필요합니다. 재시작한 뒤 시스템 정리를 하면 더 많이 정리돼요."))
    elif sysitems:
        header("시스템 영역 (관리자 권한 필요)")
        for s in sysitems:
            print(f"  {human(s['size']):>9}  {s['spot'].label}" + (dim(f"  → {s['spot'].note}") if s["spot"].note else ""))

    header("1. 임시파일 · 캐시 (지워도 다시 만들어짐)")
    junk = spots_of(r, "junk")
    totals["junk"] = sum(s["size"] for s in junk)
    _list(junk, limit, lambda s: f"  {human(s['size']):>9}  {s['spot'].label}")
    rb, rbn = r["recycle"]
    trash = sum(z for _, z in r["trash"])
    if rb:
        print(f"  {human(rb):>9}  휴지통 ({rbn}개)" + dim("  — 비우면 되살릴 수 없어서 따로 물어봄"))
    elif trash:
        print(f"  {human(trash):>9}  휴지통" + dim("  — 비우면 되살릴 수 없어서 따로 물어봄"))
    print(f"  합계 {bold(human(totals['junk']))}")

    header("2. 개발 도구 캐시 (다시 받을 수 있음)")
    devs = spots_of(r, "dev")
    totals["dev"] = sum(s["size"] for s in devs)
    _list(devs, limit, lambda s: f"  {human(s['size']):>9}  {s['spot'].label}" + (dim(f"  — {s['spot'].note}") if s["spot"].note else ""))
    if r["docker"] and r["docker"]["reclaimable"]:
        print(f"  {human(r['docker']['reclaimable']):>9}  Docker 에서 안 쓰는 이미지·컨테이너·빌드 캐시")
    print(f"  합계 {bold(human(totals['dev']))}")

    header(f"3. {opts.days}일 넘게 손대지 않은 코드 프로젝트의 빌드 산출물")
    print(dim("     소스 코드는 그대로 두고 node_modules·build 같은 다시 만들 수 있는 폴더만 대상"))
    totals["stale"] = sum(a["size"] for a in r["stale"])
    _list(r["stale"], limit, lambda a: f"  {human(a['size']):>9}  {short(a['path'], 58)}  " + dim(f"(마지막 작업 {ago(a['touched'])})"))
    print(f"  합계 {bold(human(totals['stale']))}" + dim(f"   (최근 작업 중인 프로젝트 {len(r['fresh'])}개 폴더는 건드리지 않음)"))

    header("4. 해석 파일 (Abaqus 재시작 파일 등)")
    print(dim(f"     {opts.days}일 넘게 손대지 않은 작업만. 결과(.odb .rst)·입력(.inp)·모델(.cae)은 그대로 둡니다."))
    print(dim("     나중에 '이어서 계산(restart)'할 일이 없으면 지워도 됩니다."))
    totals["fea"] = sum(d["size"] for d in r["fea"])

    def fea_line(d):
        bits = [", ".join(sorted(x for x in d["solvers"] if x))]
        if d["jobs"]:
            bits.append(f"작업 {d['jobs']}개")
            if d["done"]:
                bits.append(f"완료 {d['done']}")
            if d["failed"]:
                bits.append(f"중단 {d['failed']}")
        return f"  {human(d['size']):>9}  {short(d['dir'], 50)}  " + dim(f"({' · '.join(bits)}, {ago(d['newest'])})")
    _list(r["fea"], limit, fea_line)
    print(f"  합계 {bold(human(totals['fea']))}")

    header(f"5. 큰 파일 ({opts.min_size}MB 이상) - 하나씩 물어봄")
    totals["large"] = sum(x["size"] for x in r["large"])
    _list(r["large"], limit, lambda x: f"  {human(x['size']):>9}  {short(x['path'], 52)}  " + dim(f"({kind_of(x['path'])}, {ago(x['used'])})"))
    print(f"  합계 {bold(human(totals['large']))}")

    header(f"6. {opts.download_days}일 넘게 안 연 다운로드 · 카카오톡 받은 파일")
    totals["old"] = 0
    for title, entries in (("다운로드", r["downloads"]), ("카카오톡 받은 파일", r["kakao"])):
        if not entries:
            continue
        size = sum(x["size"] for x in entries)
        totals["old"] += size
        print(f"  {human(size):>9}  {title} {len(entries)}개  " + dim(", ".join(
            f"{k} {len(v)}개" for k, v in _group_kinds(entries)[:4])))
    print(f"  합계 {bold(human(totals['old']))}")

    header("7. 내용이 똑같은 중복 파일")
    totals["dupes"] = sum(g["size"] * len(g["extra"]) for g in r["dupes"])
    _list(r["dupes"], limit, lambda g: f"  {human(g['size']):>9} x {len(g['extra']) + 1}개  {short(g['keep'], 52)}")
    print(f"  합계 {bold(human(totals['dupes']))}" + ("" if not opts.no_dupes else dim("  (--no-dupes: 검사 안 함)")))

    review = spots_of(r, "review", "info", "keep", min_size=500 * MB)
    review = [s for s in review if s["spot"].key not in ("windows", "pfiles", "installer", "pagefile", "abqtemp")]
    if review:
        header("8. 직접 판단이 필요한 것")
        for s in review:
            sp = s["spot"]
            print(f"  {human(s['size']):>9}  {sp.label} {_tag(sp.kind)}" + (dim(f"  — {sp.note}") if sp.note else ""))
        vdisks = [x for s in review if s["spot"].key in ("wsl", "docker") for x in s["targets"] if x[1] > 5 * GB]
        if vdisks and IS_WIN:
            print_vdisk_help(vdisks)

    reclaim = totals["junk"] + totals["dev"] + totals["stale"]
    check = totals["fea"] + totals["large"] + totals["old"] + totals["dupes"]
    header("요약")
    if hot:
        top = [h for h in hot if not (h[2] and h[2][1] == "keep")][:3]
        if top:
            print("  공간을 가장 많이 쓰는 곳:")
            for i, (path, size, info, _) in enumerate(top, 1):
                print(f"    {i}) {human(size):>9}  {(info[0] + ' — ') if info else ''}{short(path, 48)}")
    print(f"  물어보고 바로 지울 수 있는 것   : {bold(green(human(reclaim)))}  (1~3번)")
    print(f"  확인하고 보관함으로 옮길 수 있는 것: {bold(yellow(human(check)))}  (4~7번, 서로 겹칠 수 있음)")
    if IS_WIN:
        sys_total = sum(s["size"] for s in sysitems if s["spot"].key in
                        ("winold", "winupd", "winsetup", "dosvc", "sysdump", "syswer", "wintemp"))
        if sys_total:
            print(f"  시스템 정리로 더 확보할 수 있는 것 : {bold(cyan(human(sys_total)))} 이상 (최대 절전 파일·복원 지점 별도)")
    print(dim(f"  검사: 파일 {r['files']:,}개, {r['took']:.0f}초"))


def print_vdisk_help(vdisks):
    print(bold("\n  가상 디스크 줄이기 (WSL·Docker 는 안에서 지워도 파일 크기가 저절로 줄지 않아요)"))
    print(dim("   1) 리눅스·Docker 안에서 필요 없는 것 먼저 지우기 (예: docker system prune)"))
    print(dim("   2) 관리자 PowerShell 에서:  wsl --shutdown   (Docker Desktop 도 종료)"))
    print(dim("   3) 같은 창에서 diskpart 실행 후 아래를 차례로 입력:"))
    for p, s in vdisks[:3]:
        print(dim(f'        select vdisk file="{p}"   ({human(s)})'))
    print(dim("        attach vdisk readonly"))
    print(dim("        compact vdisk"))
    print(dim("        detach vdisk"))
    print(dim("        exit"))
    print(dim("   (최신 WSL 의 '자동으로 줄어드는(sparse)' 디스크는 이 방법이 안 될 수 있어요)"))


def save_report(r, opts):
    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORT_DIR / f"scan-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"Atuo {VERSION} 진단 결과 - {time.strftime('%Y-%m-%d %H:%M')} - {platform.platform()}\n")
            old = sys.stdout
            sys.stdout = Tee(old, f)
            try:
                print_report(r, opts)
            finally:
                sys.stdout = old
        for oldf in sorted(REPORT_DIR.glob("scan-*.txt"))[:-10]:
            try:
                oldf.unlink()
            except OSError:
                pass
        return path
    except OSError:
        print_report(r, opts)
        return None


def cmd_scan(opts):
    r = run_scan(opts, full=not opts.quick)
    path = save_report(r, opts)
    print("\n  아직 아무것도 지우지 않았습니다. 정리하려면 메뉴 " + bold("2번 '정리하기'") + " (python atuo.py clean)"
          + (f"\n  Windows 업데이트 찌꺼기·최대 절전 파일은 메뉴 {bold('4번')} (python atuo.py system)" if IS_WIN else ""))
    if path:
        print(dim(f"  이 결과는 파일로도 저장했어요: {path}"))


# ───────────────────────── 정리 ─────────────────────────

def pause(prompt):
    try:
        input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()


def _skip_running(spot_items, auto=False):
    """정리할 프로그램이 켜져 있으면 닫을 기회를 주고, 그래도 켜져 있으면 그 캐시만 건너뛴다."""
    names = {n.lower() for s in spot_items for n in s["spot"].close}
    running = running_processes() & names if names else set()
    if running and not auto:
        print(yellow(f"   지금 켜져 있는 프로그램: {', '.join(sorted(running))}"))
        print(dim("   켜져 있는 프로그램의 캐시는 지워지지 않거나 일부만 지워집니다."))
        pause("   프로그램을 닫은 뒤 Enter 를 누르세요 (그대로 Enter 면 그 캐시만 건너뜀) ")
        running = running_processes() & names
    if not running:
        return spot_items
    skipped = [s for s in spot_items if {n.lower() for n in s["spot"].close} & running]
    if skipped:
        print(dim("   켜져 있어서 건너뜀: " + ", ".join(s["spot"].label for s in skipped)))
    return [s for s in spot_items if s not in skipped]


def _delete_targets(targets):
    return sum(delete_now(p) for p, _ in targets)


def _spot_cmd(sp):
    """캐시를 정리하는 공식 명령. 프로그램이 없으면 None."""
    if not sp.cmd:
        return None
    exe = shutil.which(sp.cmd[0])
    if not exe and sp.key == "conda":  # Windows 에서는 conda 가 PATH 에 없는 경우가 많다
        for p in sp.existing():
            base = os.path.dirname(p)
            for rel in (("Scripts", "conda.exe"), ("condabin", "conda.bat"), ("bin", "conda")):
                if os.path.isfile(os.path.join(base, *rel)):
                    exe = os.path.join(base, *rel)
                    break
            if exe:
                break
    return [exe] + list(sp.cmd[1:]) if exe else None


def _clean_spot(s):
    sp = s["spot"]
    cmd = _spot_cmd(sp)
    if cmd:
        before = sum(path_size(p) for p in sp.existing())
        print(dim(f"     실행: {' '.join([os.path.basename(cmd[0])] + cmd[1:])}"))
        _run(cmd, timeout=1800)
        after = sum(path_size(p) for p in sp.existing())
        return max(0, before - after)
    if sp.cmd and not sp.fallback:
        print(dim(f"     '{sp.cmd[0]}' 프로그램을 찾지 못해 건너뜁니다."))
        return 0
    return _delete_targets(s["targets"])


def _pick_each(title, items, line, act, default_all="n", verb=None):
    """a: 전부 / s: 하나씩 / n: 건너뛰기. act(item) 이 확보(또는 보관)한 바이트를 돌려준다."""
    if not items:
        return 0
    total = sum(x["size"] for x in items)
    k = ask(f"\n  {title} {len(items)}개 {human(total)}: 전부(a) / 하나씩(s) / 건너뛰기(n)", "asn", default_all)
    got = 0
    if k == "n":
        return 0
    for x in items:
        if k == "s":
            kk = ask(f"   {line(x)} ?", "ynq", "n")
            if kk == "q":
                break
            if kk != "y":
                continue
        got += act(x)
    if got and verb:
        print(green(f"   {human(got)} {verb}"))
    return got


def cmd_clean(opts):
    r = get_scan(opts, full=False)
    freed, held = 0, 0
    auto = opts.yes
    header("정리 시작")
    print(dim("  지워도 되는 것부터 차례로 물어봅니다. Enter 는 [대문자] 쪽을 고릅니다."))
    print(dim("  사용자 파일은 지우지 않고 보관함으로 옮겨서, 30일 안에는 되살릴 수 있어요."))

    # 1. 임시파일·캐시
    junk = spots_of(r, "junk")
    if junk:
        total = sum(s["size"] for s in junk)
        print(f"\n  임시파일·캐시 {bold(human(total))}: " + dim(", ".join(s["spot"].label for s in junk[:6])
                                                          + (" 등" if len(junk) > 6 else "")))
        if auto or ask("  삭제할까요?", default="y") == "y":
            got = sum(_delete_targets(s["targets"]) for s in _skip_running(junk, auto))
            freed += got
            print(green(f"   {human(got)} 삭제") + dim("  (사용 중인 파일은 건너뜀)"))

    # 휴지통
    rb, rbn = r["recycle"]
    if rb and not auto:
        if ask(f"\n  휴지통 {human(rb)} ({rbn}개)를 비울까요? (되살릴 수 없음)") == "y":
            if empty_recycle_bin():
                freed += rb
                print(green(f"   {human(rb)} 확보"))
    elif r["trash"] and not auto:
        size = sum(z for _, z in r["trash"])
        if ask(f"\n  휴지통 {human(size)} 를 비울까요? (되살릴 수 없음)") == "y":
            got = _delete_targets(r["trash"])
            freed += got
            print(green(f"   {human(got)} 확보"))

    if auto:
        print(dim("\n  --yes 모드: 임시파일·캐시만 정리하고 나머지(확인이 필요한 것)는 건너뜁니다."))
    else:
        # 2. 개발 도구 캐시
        devs = spots_of(r, "dev", min_size=10 * MB)
        if devs:
            print(bold("\n  개발 도구 캐시 - 지우면 다음에 쓸 때 인터넷으로 다시 받습니다"))
            k = ask(f"  {len(devs)}개 {human(sum(s['size'] for s in devs))}: 전부(a) / 하나씩(s) / 건너뛰기(n)", "asn", "s")
            for s in devs if k != "n" else []:
                if k == "s":
                    kk = ask(f"   {human(s['size']):>9}  {s['spot'].label}"
                             + (dim(f" ({s['spot'].note})") if s["spot"].note else "") + " 정리?", "ynq", "n")
                    if kk == "q":
                        break
                    if kk != "y":
                        continue
                if _skip_running([s]):
                    got = _clean_spot(s)
                    freed += got
                    print(green(f"     {human(got)} 정리"))
        if r["docker"] and r["docker"]["reclaimable"] > 100 * MB:
            if ask(f"\n  Docker 에서 안 쓰는 것 {human(r['docker']['reclaimable'])} 정리? (docker system prune)") == "y":
                _run_live(["docker", "system", "prune", "-f"])
                print(dim("   Docker Desktop 의 가상 디스크 파일은 저절로 줄지 않을 수 있어요 (진단 결과의 안내 참고)."))

        # 3. 오래된 프로젝트의 빌드 산출물
        def kill_art(a):
            return delete_now(a["path"])
        got = _pick_each("오래된 빌드 산출물", r["stale"],
                         lambda a: f"{human(a['size']):>9} {short(a['path'], 55)} 삭제", kill_art, "s")
        if got:
            freed += got
            print(green(f"   {human(got)} 삭제") + dim("  (필요하면 npm install / 빌드로 다시 만들어집니다)"))

        # 4. 해석 파일
        if r["fea"]:
            print(bold("\n  해석 재시작 파일 - 결과(.odb)는 남기고 보관함으로 옮깁니다 (30일 안에 되살릴 수 있음)"))

            def move_fea(d):
                return quarantine([p for p, _ in d["targets"]], "해석 재시작 파일", label=d["dir"])
            held += _pick_each("해석 작업 폴더", r["fea"],
                               lambda d: f"{human(d['size']):>9} {short(d['dir'], 55)} 치울까요", move_fea, "s",
                               "보관함으로 옮김")

        # 5. 큰 파일
        gone = set()
        if r["large"]:
            print(bold("\n  큰 파일 - y: 보관함으로 / n: 그대로 둠 / q: 그만 보기"))
        for x in r["large"]:
            k = ask(f"   {human(x['size']):>9} {short(x['path'], 55)} "
                    + dim(f"[{kind_of(x['path'])}, {ago(x['used'])}]") + " 치울까요?", "ynq", "n")
            if k == "q":
                break
            if k == "y":
                got = quarantine(x["path"], "큰 파일")
                held += got
                if got:
                    gone.add(x["path"])
                    print(dim("     → 보관함으로 옮김"))

        # 6. 오래된 다운로드 · 카카오톡 받은 파일 (종류별로)
        for title, entries in (("오래된 다운로드", r["downloads"]), ("오래된 카카오톡 받은 파일", r["kakao"])):
            for kind, items in _group_kinds([x for x in entries if x["path"] not in gone]):
                def move_one(x, title=title):
                    gone.add(x["path"])
                    return quarantine(x["path"], title)
                held += _pick_each(f"{title} - {kind}", items,
                                   lambda x: f"{human(x['size']):>9} {short(x['path'], 50)} [{ago(x['used'])}] 치울까요",
                                   move_one, "n", "보관함으로 옮김")

        # 7. 중복 파일
        if r["dupes"]:
            print(bold("\n  중복 파일 - y: 원본 하나만 남기고 나머지는 보관함으로"))
        for g in r["dupes"]:
            paths = [g["keep"]] + g["extra"]
            if any(p in gone or not os.path.exists(p) for p in paths):
                continue
            print(f"   {human(g['size'])} 짜리 같은 파일 {len(paths)}개")
            print(green(f"     남김: {short(g['keep'])}"))
            for p in g["extra"]:
                print(yellow(f"     치움: {short(p)}"))
            k = ask("   이렇게 할까요?", "ynq", "n")
            if k == "q":
                break
            if k == "y":
                got = sum(quarantine(p, "중복 파일") for p in g["extra"])
                held += got
                if got:
                    print(dim("     → 보관함으로 옮김"))

        # 8. AI 모델 등 (다시 받는 데 오래 걸리는 것)
        for s in spots_of(r, "review", min_size=500 * MB):
            sp = s["spot"]
            if ask(f"\n  {sp.label} {human(s['size'])} 를 지울까요? ({sp.note}, 되살릴 수 없음)") == "y":
                got = _delete_targets(s["targets"])
                freed += got
                print(green(f"   {human(got)} 삭제"))
        infos = spots_of(r, "info", min_size=GB)
        infos = [s for s in infos if s["spot"].key not in ("pfiles", "abqtemp", "onedrive", "search", "drivers")]
        if infos:
            header("직접 정리하면 좋은 것 (이 도구는 건드리지 않음)")
            for s in infos:
                print(f"  {human(s['size']):>9}  {s['spot'].label}" + dim(f"  → {s['spot'].note}"))
            vdisks = [x for s in infos if s["spot"].key in ("wsl", "docker") for x in s["targets"] if x[1] > 5 * GB]
            if vdisks and IS_WIN:
                print_vdisk_help(vdisks)

    header("결과")
    print(f"  바로 확보한 용량        : {bold(green(human(freed)))}")
    if held:
        print(f"  보관함으로 옮긴 용량    : {bold(yellow(human(held)))}")
        print(dim(f"  보관함의 파일은 {KEEP_DAYS}일 뒤 자동 삭제됩니다. 잘못 치웠다면: 메뉴 7번 (python atuo.py restore)"))
        if not auto and ask("  보관함을 지금 비워서 용량을 바로 확보할까요? (되살릴 수 없게 됩니다)") == "y":
            cmd_empty()
    print(dim(f"  작업 기록: {LOG_FILE}"))
    if IS_WIN and not auto:
        sys_total = sum(s["size"] for s in spots_of(r, "system")
                        if s["spot"].key in ("winold", "winupd", "winsetup", "dosvc", "sysdump", "syswer", "wintemp"))
        hib = r["rootfiles"].get("hiberfil.sys", 0)
        if sys_total + hib > GB:
            print(f"\n  Windows 시스템 영역에서 {bold(human(sys_total + hib))} 정도 더 확보할 수 있어요 "
                  "(업데이트 찌꺼기·최대 절전 파일 등).")
            if ask("  이어서 시스템 정리를 할까요? (관리자 권한 필요)") == "y":
                cmd_system(opts)
    global _LAST_SCAN
    _LAST_SCAN = None  # 정리했으니 다음에는 새로 검사


# ───────────────────────── Windows 시스템 정리 ─────────────────────────

VC_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VolumeCaches"
# 디스크 정리에서 고를 항목 (허용 목록). 다운로드 폴더, 휴지통, 초기화용 설치 파일(ESD),
# 파일 기록(User file versions) 같은 항목은 일부러 뺐다.
CLEANMGR_SAFE = {
    "Active Setup Temp Folders", "BranchCache", "D3D Shader Cache", "Delivery Optimization Files",
    "Device Driver Packages", "Diagnostic Data Viewer database files", "Downloaded Program Files",
    "Feedback Hub Archive log files", "Internet Cache Files", "Old ChkDsk Files", "Offline Pages Files",
    "RetailDemo Offline Content", "Setup Log Files", "System error memory dump files",
    "System error minidump files", "Temporary Files", "Temporary Setup Files", "Temporary Sync Files",
    "Thumbnail Cache", "Update Cleanup", "Upgrade Discarded Files", "Windows Defender",
    "Windows Error Reporting Files", "Windows Error Reporting Archive Files",
    "Windows Error Reporting Queue Files", "Windows Error Reporting System Archive Files",
    "Windows Error Reporting System Queue Files", "Windows Error Reporting Temp Files",
    "Windows Upgrade Log Files", "Windows Reset Log Files",
}
PS_DELETE_OLD_SHADOWS = (
    "$all=@(Get-CimInstance Win32_ShadowCopy);"
    "foreach($g in ($all | Group-Object VolumeName)){"
    "$s=@($g.Group | Sort-Object InstallDate);"
    "if($s.Count -gt 1){ $s[0..($s.Count-2)] | Remove-CimInstance }}"
)


def _wait_procs(names, what, timeout=3600):
    """names 프로그램들이 끝날 때까지 기다린다 (디스크 정리는 작업을 다른 프로그램에 넘기고 먼저 끝나기도 함)."""
    prog = Progress()
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            if not running_processes() & names:
                break
            prog.show(f"{what} 끝나기를 기다리는 중… ({int(time.time() - t0) // 60}분 지남, Ctrl+C: 기다리지 않고 계속)",
                      True)
            time.sleep(5)
    except KeyboardInterrupt:
        prog.done()
        print(dim("   기다리지 않고 다음 단계로 넘어갑니다. (정리는 그 창에서 계속됩니다)"))
        return
    prog.done()


def run_disk_cleanup(handlers):
    """Windows 기본 '디스크 정리'를 고른 항목(handlers)만 실행한다."""
    flag = "StateFlags%04d" % SAGE_ID
    view = winreg.KEY_WOW64_64KEY
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, VC_KEY, 0, winreg.KEY_READ | view) as root:
            names = []
            while True:
                try:
                    names.append(winreg.EnumKey(root, len(names)))
                except OSError:
                    break
    except OSError as e:
        print(red(f"   디스크 정리 설정을 읽지 못했습니다: {e}"))
        return False
    wanted = set(handlers)
    chosen = []
    for n in names:
        if n not in wanted:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, VC_KEY + "\\" + n, 0, winreg.KEY_SET_VALUE | view) as k:
                winreg.SetValueEx(k, flag, 0, winreg.REG_DWORD, 2)
            chosen.append(n)
        except OSError:
            pass
    if not chosen:
        print(red("   디스크 정리 항목을 설정하지 못했습니다."))
        return False
    print(dim(f"   디스크 정리를 {len(chosen)}개 항목으로 실행합니다. 작은 창이 뜨고 몇 분~수십 분 걸릴 수 있어요…"))
    try:
        rc = _run_live([sys32("cleanmgr.exe"), "/sagerun:%d" % SAGE_ID])
        _wait_procs({"cleanmgr.exe", "dismhost.exe"}, "디스크 정리가")
    finally:
        for n in chosen:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, VC_KEY + "\\" + n, 0, winreg.KEY_SET_VALUE | view) as k:
                    winreg.DeleteValue(k, flag)
            except OSError:
                pass
    return rc == 0


def clear_wu_download():
    W = P["sysroot"]
    net = sys32("net.exe")
    for svc in ("wuauserv", "bits"):
        _run([net, "stop", svc], 180)
    try:
        return _delete_targets(junk_children(W / "SoftwareDistribution" / "Download"))
    finally:
        for svc in ("bits", "wuauserv"):
            _run([net, "start", svc], 180)


def clear_system_dumps():
    W, PD = P["sysroot"], P["programdata"]
    freed = delete_now(W / "MEMORY.DMP")
    for d in (W / "Minidump", W / "LiveKernelReports", PD / "Microsoft" / "Windows" / "WER" / "ReportArchive",
              PD / "Microsoft" / "Windows" / "WER" / "ReportQueue", PD / "Microsoft" / "Windows" / "WER" / "Temp"):
        freed += _delete_targets(junk_children(d))
    freed += _delete_targets(junk_children(W / "Temp", 1))
    return freed


def shadow_info():
    used = sum(int(d.get("UsedSpace") or 0) for d in ps_json("Get-CimInstance Win32_ShadowStorage | Select-Object UsedSpace")
               if isinstance(d, dict))
    count = len(ps_json("Get-CimInstance Win32_ShadowCopy | Select-Object ID"))
    return used, count


def cmd_system(opts):
    if not IS_WIN:
        return system_unix(opts)
    header("Windows 시스템 정리")
    if not is_admin():
        print("  업데이트 찌꺼기, Windows.old, 최대 절전 파일 정리는 관리자 권한이 필요합니다.")
        if ask("  관리자 권한으로 새 창을 열까요? (사용자 계정 컨트롤 창이 뜹니다)", default="y") == "y":
            if relaunch_as_admin(["system", "--pause"]):
                print(green("  새 창에서 계속 진행하세요."))
            else:
                print(red("  관리자 창을 열지 못했습니다. 시작 메뉴에서 '명령 프롬프트'를 마우스 오른쪽 버튼 →"
                          " '관리자 권한으로 실행' 한 뒤 python atuo.py system 을 실행하세요."))
        return
    drive = str(P["sysdrive"])
    free0 = _free(drive)
    print(dim("  Windows 에 들어 있는 도구(디스크 정리, DISM, powercfg)로 정리합니다. 시스템 파일을 직접 지우지 않아요."))
    if reboot_pending():
        print(yellow("  업데이트 설치를 끝내려면 재시작이 필요합니다. 재시작한 뒤에 하면 더 안전하고 더 많이 정리돼요."))
        if ask("  그래도 계속할까요?") != "y":
            return
        pending = True
    else:
        pending = False
    print(dim("  크기를 확인하는 중…"))
    an = _LAST_SCAN[2]["an"] if _LAST_SCAN and _LAST_SCAN[2]["full"] else None
    sizes = {s.key: scan_spot(s, an)["size"] for s in catalog()
             if s.key in ("winold", "winupd", "winsetup", "dosvc", "sysdump", "syswer", "wintemp")}
    rf = _root_files()
    used_shadow, n_shadow = shadow_info()
    for key, title in (("winold", "이전 Windows (Windows.old)"), ("winupd", "업데이트 다운로드 파일"),
                       ("winsetup", "Windows 설치 임시 파일"), ("dosvc", "배달 최적화 캐시"),
                       ("sysdump", "오류 덤프"), ("syswer", "오류 보고서"), ("wintemp", "Windows 임시 파일")):
        if sizes.get(key):
            print(f"  {human(sizes[key]):>9}  {title}")
    if rf.get("hiberfil.sys"):
        print(f"  {human(rf['hiberfil.sys']):>9}  최대 절전 파일 (hiberfil.sys)")
    if used_shadow:
        print(f"  {human(used_shadow):>9}  시스템 복원 지점 {n_shadow}개")

    # 1) 디스크 정리 (+ Windows.old)
    include_old = False
    if sizes.get("winold"):
        print(bold("\n  이전 Windows (Windows.old) ") + human(sizes["winold"]))
        print(dim("   업그레이드 전 Windows 입니다. 지우면 '이전 버전으로 되돌리기'를 할 수 없어요."))
        print(dim("   업그레이드한 지 한참 됐고 지금 Windows 가 잘 돌아가면 지워도 됩니다."))
        include_old = ask("   지울까요?") == "y"
    print(bold("\n  디스크 정리 (Windows 기본 도구)"))
    print(dim("   임시파일, 업데이트 찌꺼기, 배달 최적화 캐시, 오류 보고서, 썸네일 캐시, 예전 드라이버 등"))
    if ask("   실행할까요?", default="y") == "y":
        run_disk_cleanup(CLEANMGR_SAFE | ({"Previous Installations"} if include_old else set()))
    elif include_old:
        run_disk_cleanup({"Previous Installations"})

    # 2) 남은 덤프·오류 보고서·임시파일
    left = sum(scan_spot(s)["size"] for s in catalog() if s.key in ("sysdump", "syswer", "wintemp"))
    if left > 50 * MB and ask(f"\n  남은 오류 덤프·오류 보고서·Windows 임시파일 {human(left)} 삭제?", default="y") == "y":
        print(green(f"   {human(clear_system_dumps())} 삭제"))

    # 3) 업데이트 다운로드 폴더
    wu = scan_spot([s for s in catalog() if s.key == "winupd"][0])["size"]
    if wu > 300 * MB and not pending:
        if ask(f"\n  업데이트 다운로드 폴더 {human(wu)} 비우기? (필요하면 Windows 가 다시 받음)", default="y") == "y":
            print(green(f"   {human(clear_wu_download())} 삭제"))

    # 4) 구성 요소 저장소 (WinSxS)
    if not pending:
        print(bold("\n  Windows 구성 요소 저장소(WinSxS) 정리 - DISM"))
        print(dim("   예전 업데이트 파일을 Windows 방식대로 정리합니다. 10~30분 걸릴 수 있어요."))
        if ask("   실행할까요?", default="y") == "y":
            _run_live([sys32("Dism.exe"), "/Online", "/Cleanup-Image", "/StartComponentCleanup"])

    # 5) 최대 절전 파일
    hib = _root_files().get("hiberfil.sys", 0)
    if hib:
        ram = ram_total()
        print(bold(f"\n  최대 절전 파일 (hiberfil.sys) {human(hib)}") + (dim(f"  · 메모리 {human(ram)}") if ram else ""))
        print(dim("   줄이기(r): '빠른 시작'은 그대로, 시작 메뉴의 '최대 절전'만 못 씀 → 크기가 약 절반"))
        print(dim("   끄기(o)  : 파일이 사라짐. '빠른 시작'도 꺼져서 부팅이 몇 초 느려질 수 있음"))
        print(dim("   노트북에서 최대 절전을 자주 쓰면 그대로(n) 두세요."))
        k = ask("   어떻게 할까요? 줄이기(r) / 끄기(o) / 그대로(n)", "ron", "n")
        if k in ("r", "o"):
            pc = sys32("powercfg.exe")
            rc, out = _run([pc, "/h", "off"] if k == "o" else [pc, "/h", "/type", "reduced"])
            if rc != 0:
                print(red(f"   실패: {out.strip()}"))
            else:
                print(green(f"   완료. 지금 크기: {human(_root_files().get('hiberfil.sys', 0))}"))

    # 6) 복원 지점
    if n_shadow > 1:
        print(bold(f"\n  시스템 복원 지점 {n_shadow}개 ({human(used_shadow)})"))
        print(dim("   가장 최근 것 하나만 남기고 지웁니다. 문제가 생겼을 때 예전 날짜로 되돌릴 수 있는 범위가 줄어요."))
        if ask("   정리할까요?") == "y":
            rc, out = powershell(PS_DELETE_OLD_SHADOWS)
            print(green("   완료") if rc == 0 else red(f"   실패: {out.strip()[:200]}"))

    header("결과")
    gain = _free(drive) - free0
    print(f"  {drive} 여유 공간이 {bold(green(human(max(0, gain))))} 늘었습니다. (지금 {human(_free(drive))} 남음)")
    print(dim("  디스크 정리의 '업데이트 정리'는 재시작한 뒤에야 공간이 늘어나는 경우가 있어요."))
    print(dim("  앞으로 자동으로 정리하려면: 설정 → 시스템 → 저장소 → '저장소 센스' 켜기"))
    if ask("  저장소 센스 설정을 열까요?") == "y":
        try:
            os.startfile("ms-settings:storagesense")
        except OSError:
            pass


def system_unix(opts):
    header("시스템 영역 정리")
    sudo = [] if is_admin() else ["sudo"]
    steps = []
    if IS_MAC:
        rc, out = _run(["tmutil", "listlocalsnapshots", "/"], 30)
        snaps = [x for x in out.splitlines() if "com.apple" in x]
        if snaps:
            print(f"  Time Machine 로컬 스냅숏 {len(snaps)}개" + dim(" — 공간이 필요하면 macOS 가 알아서 지웁니다."))
            print(dim("    직접 지우려면: sudo tmutil deletelocalsnapshots <날짜>  (tmutil listlocalsnapshotdates 로 날짜 확인)"))
        if shutil.which("xcrun") and os.path.isdir(str(P["lib"] / "Developer" / "CoreSimulator")):
            steps.append(("안 쓰는 iOS 시뮬레이터 정리", ["xcrun", "simctl", "delete", "unavailable"]))
        if shutil.which("brew"):
            steps.append(("Homebrew 캐시·예전 버전 정리", ["brew", "cleanup", "-s"]))
    else:
        if shutil.which("apt-get"):
            size = path_size("/var/cache/apt/archives")
            steps.append((f"apt 패키지 캐시 {human(size)} 비우기", sudo + ["apt-get", "clean"]))
            steps.append(("안 쓰는 패키지·예전 커널 제거 (목록을 보고 Y/n 으로 확인)", sudo + ["apt-get", "autoremove", "--purge"]))
        if shutil.which("journalctl"):
            print("  시스템 로그: " + _run(["journalctl", "--disk-usage"], 30)[1].strip())
            steps.append(("시스템 로그를 200MB 로 줄이기", sudo + ["journalctl", "--vacuum-size=200M"]))
        if shutil.which("snap"):
            for line in _run(["snap", "list", "--all"], 30)[1].splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 3 and "disabled" in line:
                    steps.append((f"snap {parts[0]} 예전 버전({parts[2]}) 제거",
                                  sudo + ["snap", "remove", parts[0], f"--revision={parts[2]}"]))
        if shutil.which("flatpak"):
            steps.append(("안 쓰는 Flatpak 런타임 제거", ["flatpak", "uninstall", "--unused", "-y"]))
    if not steps:
        print("  정리할 시스템 항목을 찾지 못했습니다.")
        return
    for title, cmd in steps:
        print()
        if ask(f"  {title}?  " + dim(" ".join(cmd))) == "y":
            _run_live(cmd)


# ───────────────────────── 폴더별 용량 보기 ─────────────────────────

def cmd_analyze(opts):
    root = os.path.abspath(os.path.expanduser(opts.path[0])) if opts.path else system_root()
    an = None
    if _LAST_SCAN and _LAST_SCAN[2]["full"] and _norm(root) in _LAST_SCAN[2]["an"].dirs:
        an = _LAST_SCAN[2]["an"]
        label = make_labeler(_LAST_SCAN[2])
        print(dim("  조금 전에 한 검사 결과로 보여 드립니다."))
    if an is None:
        print(dim(f"  {root} 를 훑는 중… (아무것도 지우지 않음)"))
        an = Analyzer()
        whole = _norm(root) == _norm("/")
        devs, skip = _walk_limits([root]) if whole else (None, ())
        walk([(root, 0)], an, None, devs, skip)
        spots = [scan_spot(s, an, "roots") for s in catalog()]
        label = make_labeler({"spots": spots, "fea": [], "stale": []})
    browse(an, label, _norm(root))


def browse(an, label, start):
    if start not in an.dirs:
        print("  이 폴더를 읽지 못했습니다.")
        return
    stack = [start]
    while stack:
        key = stack[-1]
        path, size, own = an.dirs[key][:3]
        kids = sorted(an.children.get(key, ()), key=lambda k: -an.dirs[k][1])
        shown = kids[:25]
        header(f"{short(path, 60)}  ({human(size)})")
        for i, k in enumerate(shown, 1):
            kp, ks = an.dirs[k][0], an.dirs[k][1]
            desc = label.describe(kp)
            print(f"  {i:>3}. {human(ks):>9} {bar(ks, size)}  {os.path.basename(kp.rstrip(os.sep)) or kp}"
                  + (f"  {desc}" if desc else ""))
        files_big = sorted([b for b in an.big if _norm(os.path.dirname(b[0])) == key], key=lambda b: -b[1])[:5]
        for b in files_big:
            desc = label.describe(b[0], True)
            print(f"     · {human(b[1]):>9} {bar(b[1], size)}  {os.path.basename(b[0])}"
                  + (f"  {desc}" if desc else ""))
        rest = own - sum(b[1] for b in files_big)
        if rest > 0:
            print(dim(f"       {human(rest):>9} {bar(rest, size)}  (이 폴더의 다른 파일들)"))
        small = size - own - sum(an.dirs[k][1] for k in kids)
        hidden = sum(an.dirs[k][1] for k in kids[25:])
        if small + hidden > 0:
            print(dim(f"       {human(small + hidden):>9} {bar(small + hidden, size)}  (작은 폴더들)"))
        try:
            cmd = input("\n  번호: 들어가기 · u: 위로 · o: 탐색기에서 열기 · q: 끝 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        cmd = KO_KEYS.get(cmd, cmd)
        if cmd in ("q", "0"):
            return
        if cmd == "u":
            if len(stack) > 1:
                stack.pop()
            else:
                parent = an.dirs[key][5]
                if parent and parent in an.dirs:
                    stack[-1] = parent
        elif cmd == "o":
            if not open_folder(path):
                print(dim("  폴더를 열지 못했습니다."))
        elif cmd.isdigit() and 1 <= int(cmd) <= len(shown):
            stack.append(shown[int(cmd) - 1])


# ───────────────────────── 앱 정리 ─────────────────────────

APP_SKIP_PUBLISHERS = ("intel", "nvidia", "advanced micro devices", "realtek", "qualcomm", "synaptics", "elan micro")
APP_SKIP_NAMES = ("redistributable", "runtime", "driver", "드라이버", ".net", "visual c++", "directx", "webview2",
                  "update for", "security update", "hotfix", "service pack", "microsoft edge", "update health",
                  "pc health", "windows sdk", "software development kit", "bonjour", "apple mobile device support",
                  "apple application support", "apple software update", "vulkan", "physx", "chipset", "firmware",
                  "language pack", "언어 팩", "msxml", "vc_redist", "microsoft update")
KNOWN_FOLDERS = {
    "{6D809377-6AF0-444B-8957-A3773F02200E}": ("pf", ""),
    "{905E63B6-C1BF-494E-B29C-65B732D3D21A}": ("pf", ""),
    "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}": ("pf86", ""),
    "{F38BF404-1D43-42F2-9305-67DE0B28FC23}": ("sysroot", ""),
    "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}": ("sysroot", "System32"),
    "{D65231B0-B2F1-4857-A4CE-A8E7C6EA7D27}": ("sysroot", "SysWOW64"),
    "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}": ("local", ""),
    "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}": ("roaming", ""),
}


def _expand_userassist(name):
    """UserAssist 이름 앞의 {폴더 GUID} 를 실제 경로로 바꾼다."""
    m = re.match(r"^(\{[0-9A-Fa-f-]{36}\})(.*)$", name)
    if m and m.group(1).upper() in KNOWN_FOLDERS:
        key, sub = KNOWN_FOLDERS[m.group(1).upper()]
        base = P[key] / sub if sub else P[key]
        return _norm(str(base) + m.group(2))
    if re.match(r"^[A-Za-z]:\\", name):
        return _norm(name)
    return name.lower()


def _win_last_runs():
    """탐색기 실행 기록(UserAssist)에서 프로그램별 마지막 실행 시각을 읽는다."""
    runs = {}
    base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\UserAssist"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i) + r"\Count") as k:
                        for j in range(winreg.QueryInfoKey(k)[1]):
                            name, data, _ = winreg.EnumValue(k, j)
                            if not isinstance(data, bytes) or len(data) < 68:
                                continue
                            ft = int.from_bytes(data[60:68], "little")
                            if ft:
                                runs[_expand_userassist(codecs.decode(name, "rot_13"))] = ft / 1e7 - 11644473600
                except OSError:
                    pass
    except OSError:
        pass
    return runs


def _prefetch_runs():
    """관리자 권한이면 Prefetch 폴더에서 exe 이름별 마지막 실행 시각을 읽는다."""
    out = {}
    for f in _listdir(P["sysroot"] / "Prefetch"):
        if f.lower().endswith(".pf") and "-" in f:
            exe = f.rsplit("-", 1)[0].lower()
            out[exe] = max(out.get(exe, 0), _mtime(os.path.join(str(P["sysroot"] / "Prefetch"), f)))
    return out


def _app_exes(loc, limit=300):
    found, stack = set(), [(loc, 0)]
    while stack and len(found) < limit:
        d, depth = stack.pop()
        for name in _listdir(d):
            p = os.path.join(d, name)
            if name.lower().endswith(".exe"):
                found.add(name.lower())
            elif depth < 2 and os.path.isdir(p):
                stack.append((p, depth + 1))
    return found


def _fix_uninstall(cmd):
    """제거 명령 다듬기: 따옴표 없이 띄어쓰기가 있는 exe 경로에 따옴표를 붙이고,
    MsiExec /I (복구·제거 선택 창) 는 /X (제거) 로 바꾼다."""
    cmd = cmd.strip()
    m = re.match(r"^((?:\S*\\)?msiexec(?:\.exe)?)\s+/i\s*(\{[0-9A-Fa-f-]{36}\})(.*)$", cmd, re.I)
    if m:
        return f"{m.group(1)} /X{m.group(2)}{m.group(3)}"
    if not cmd.startswith('"'):
        m = re.match(r"^(.+?\.exe)(\s.*)?$", cmd, re.I)
        if m and " " in m.group(1) and os.path.isfile(m.group(1)):
            return f'"{m.group(1)}"{m.group(2) or ""}'
    return cmd


def run_uninstaller(cmd):
    """Windows: 앱의 제거 명령을 실행하고 끝날 때까지 기다린다.
    start 로 띄워야 창이 숨지 않고, 관리자 권한이 필요한 제거 프로그램이면 UAC 창도 뜬다."""
    return subprocess.run('start "" /wait ' + cmd, shell=True).returncode


def _apps_windows():
    runs = _win_last_runs()
    pf = _prefetch_runs()
    apps = {}
    sub = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    views = [(winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
             (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
             (winreg.HKEY_CURRENT_USER, 0)]
    for hive, view in views:
        try:
            root = winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                        def val(n, default=None):
                            try:
                                return winreg.QueryValueEx(k, n)[0]
                            except OSError:
                                return default
                        name, cmd = val("DisplayName"), val("UninstallString")
                        if not name or not cmd or val("SystemComponent") == 1 or val("ParentKeyName"):
                            continue
                        if str(val("ReleaseType", "") or "").lower() in ("update", "hotfix", "security update"):
                            continue
                        low, pub = str(name).lower(), str(val("Publisher", "") or "").lower()
                        if any(x in pub for x in APP_SKIP_PUBLISHERS) or any(x in low for x in APP_SKIP_NAMES):
                            continue  # 드라이버·런타임 등 시스템에 필요한 것은 목록에서 뺀다
                        loc = str(val("InstallLocation", "") or "").strip().strip('"').rstrip("\\")
                        if loc and (not os.path.isdir(loc) or _norm(loc) in PROTECTED):
                            loc = ""  # 없는 폴더이거나 C:\ 같은 상위 폴더면 쓰지 않는다
                        try:
                            size = int(val("EstimatedSize", 0) or 0) * 1024
                        except (TypeError, ValueError):
                            size = 0
                        if not size and loc:
                            size = path_size(loc)
                        used = 0
                        if loc:
                            nl = _norm(loc)
                            used = max((t for p, t in runs.items() if _under(p, nl)), default=0)
                            if pf:
                                used = max([used] + [pf[x] for x in _app_exes(loc) if x in pf])
                        if not used:
                            keys = [os.path.basename(loc).lower()] if loc else []
                            keys.append(low.split(" version")[0])
                            used = max((t for p, t in runs.items() if any(len(x) > 3 and x in p for x in keys)),
                                       default=0)
                        apps[name] = {"name": name, "size": size, "used": used, "uninstall": _fix_uninstall(str(cmd))}
                except OSError:
                    pass
    return list(apps.values())


def _apps_mac():
    apps = []
    for folder in (Path("/Applications"), HOME / "Applications"):
        if not folder.is_dir():
            continue
        for app in folder.glob("*.app"):
            if app.is_symlink():
                continue
            used = 0
            raw = _run(["mdls", "-raw", "-name", "kMDItemLastUsedDate", str(app)])[1].strip()
            try:
                used = calendar.timegm(time.strptime(raw[:19], "%Y-%m-%d %H:%M:%S"))  # mdls 는 UTC 로 알려 줌
            except ValueError:
                pass
            apps.append({"name": app.stem, "size": path_size(app), "used": used, "path": str(app)})
    return apps


def _apps_linux():
    apps = []
    manual = set(_run(["apt-mark", "showmanual"])[1].split())
    for line in _run(["dpkg-query", "-W", "-f=${Installed-Size}\t${Package}\n"])[1].splitlines():
        size, _, name = line.partition("\t")
        if name in manual and size.isdigit():
            apps.append({"name": name, "size": int(size) * 1024, "used": 0, "hint": f"sudo apt remove {name}"})
    for line in _run(["snap", "list"])[1].splitlines()[1:]:
        parts = line.split()
        if parts and parts[0] not in ("core", "core18", "core20", "core22", "core24", "snapd", "bare"):
            size = sum(path_size(p) for p in glob(f"/var/lib/snapd/snaps/{parts[0]}_*.snap"))
            apps.append({"name": f"{parts[0]} (snap)", "size": size, "used": 0, "hint": f"sudo snap remove {parts[0]}"})
    for line in _run(["flatpak", "list", "--app", "--columns=application,size"])[1].splitlines():
        appid, _, size = line.partition("\t")
        if appid.strip():
            apps.append({"name": f"{appid.strip()} (flatpak)", "size": parse_size(size), "used": 0,
                         "hint": f"flatpak uninstall {appid.strip()}"})
    return apps


def cmd_apps(opts):
    header("설치된 앱")
    print(dim("  앱 목록을 읽는 중…"))
    try:
        apps = {"Windows": _apps_windows, "Darwin": _apps_mac}.get(SYSTEM, _apps_linux)()
    except Exception as e:  # 레지스트리 접근 등 환경 문제
        print(red(f"  앱 목록을 읽지 못했습니다: {e}"))
        return
    if not apps:
        print("  정리할 수 있는 앱을 찾지 못했습니다.")
        return
    cutoff = time.time() - opts.app_days * DAY
    old = sorted([a for a in apps if a["used"] and a["used"] < cutoff], key=lambda a: -a["size"])
    unknown = sorted([a for a in apps if not a["used"]], key=lambda a: -a["size"])[:25]
    recent = len([a for a in apps if a["used"] >= cutoff])
    print(f"  전체 {len(apps)}개 · 최근 {opts.app_days}일 안에 쓴 앱 {recent}개는 건드리지 않습니다.")
    if IS_WIN and not is_admin():
        print(dim("  (관리자 권한으로 실행하면 '마지막 사용' 날짜를 더 정확히 알 수 있어요)"))

    def offer(group, title):
        if not group:
            return
        print(bold(f"\n  {title}"))
        for a in group:
            k = ask(f"   {human(a['size']):>9}  {a['name'][:45]}  " + dim(f"[마지막 사용 {ago(a['used'])}]")
                    + " 제거할까요?", "ynq", "n")
            if k == "q":
                return
            if k != "y":
                continue
            if "path" in a:        # macOS: 보관함으로 옮김 → restore 로 되살릴 수 있음
                if quarantine(a["path"], "앱"):
                    print(green("     보관함으로 옮겼습니다."))
            elif "uninstall" in a:  # Windows: 그 앱의 공식 제거 프로그램을 띄움
                print(dim("     제거 프로그램을 실행합니다. 창의 안내를 따라 주세요."))
                try:
                    run_uninstaller(a["uninstall"])
                    log("앱 제거 실행", a["name"], a["size"])
                except OSError as e:
                    print(red(f"     실행 실패: {e}"))
            else:
                print(f"     터미널에서 실행하세요:  {bold(a['hint'])}")

    offer(old, f"{opts.app_days}일 넘게 쓰지 않은 앱 (크기순)")
    if unknown and ask(f"\n  사용 기록을 알 수 없는 앱 중 큰 것 {len(unknown)}개도 볼까요?") == "y":
        offer(unknown, "사용 기록을 알 수 없는 앱 (크기순) - 모르는 앱은 그냥 두세요")
    if IS_WIN:
        print(dim("\n  Microsoft Store 앱은: 설정 → 앱 → 설치된 앱 에서 크기순으로 정렬해 제거하세요."))


# ───────────────────────── 메모리 ─────────────────────────

def cmd_memory(_opts=None):
    usage = defaultdict(lambda: [0, 0])
    if IS_WIN:
        for row in csv.reader(_run(["tasklist", "/fo", "csv", "/nh"])[1].splitlines()):
            if len(row) >= 5:
                digits = "".join(ch for ch in row[4] if ch.isdigit())
                if digits:
                    usage[row[0]][0] += int(digits) * 1024
                    usage[row[0]][1] += 1
    else:
        for line in _run(["ps", "-axo", "rss=,comm="])[1].splitlines():
            rss, _, name = line.strip().partition(" ")
            if rss.isdigit() and name:
                name = os.path.basename(name.strip())
                usage[name][0] += int(rss) * 1024
                usage[name][1] += 1
    header("메모리(RAM)를 많이 쓰는 프로그램 TOP 15")
    for name, (mem, n) in sorted(usage.items(), key=lambda x: -x[1][0])[:15]:
        print(f"  {human(mem):>9}  {name}" + (dim(f"  (프로세스 {n}개)") if n > 1 else ""))
    if IS_WIN:
        header("컴퓨터를 켤 때 자동으로 시작되는 프로그램")
        key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for i in range(winreg.QueryInfoKey(k)[1]):
                        print(f"  - {winreg.EnumValue(k, i)[0]}")
            except OSError:
                pass
        print(dim("  끄려면: Ctrl+Shift+Esc → '시작 앱' 탭에서 '사용 안 함'"))
    print(dim("\n  이 화면은 보기만 합니다. 필요 없는 프로그램은 직접 종료하세요."))


# ───────────────────────── 진입점 ─────────────────────────

def run_safely(func, opts):
    """명령 하나를 실행한다. 예상하지 못한 오류가 나도 메뉴로 돌아가고, 자세한 내용은 error.log 에 남긴다.
    오류가 났으면 False 를 돌려준다."""
    try:
        func(opts)
    except KeyboardInterrupt:
        print("\n  중단했습니다.")
    except Exception:
        if os.environ.get("ATUO_DEBUG"):
            raise
        import traceback
        text = traceback.format_exc()
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with open(DATA_DIR / "error.log", "a", encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} Atuo {VERSION} {platform.platform()}\n{text}")
        except OSError:
            pass
        print(red("\n  예상하지 못한 오류가 났습니다. 그때까지 한 작업은 그대로 남아 있습니다."))
        print(dim("  " + text.strip().splitlines()[-1]))
        print(dim(f"  자세한 내용: {DATA_DIR / 'error.log'}"))
        return False
    return True


def menu(opts):
    actions = {"1": cmd_scan, "2": cmd_clean, "3": cmd_analyze, "4": cmd_system,
               "5": cmd_apps, "6": cmd_memory, "7": cmd_restore, "8": cmd_empty}
    while True:
        print(bold(cyan(f"\n  Atuo {VERSION} - 내 컴퓨터 정리")))
        print("   1. 진단하기 (어디에 공간이 쓰였는지 + 지울 수 있는 것, 아무것도 안 지움)")
        print("   2. 정리하기 (하나씩 물어봄)")
        print("   3. 폴더별 용량 직접 보기")
        print("   4. 시스템 영역 정리" + (" (업데이트 찌꺼기·Windows.old·최대 절전 파일)" if IS_WIN else ""))
        print("   5. 안 쓰는 앱 정리")
        print("   6. 메모리 많이 쓰는 프로그램 보기")
        print("   7. 보관함에서 되살리기")
        print("   8. 보관함 비우기")
        print("   0. 끝내기")
        try:
            pick = input("  번호: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if pick == "0":
            return
        if pick in actions:
            run_safely(actions[pick], opts)


def build_parser():
    p = argparse.ArgumentParser(prog="atuo", description="내 컴퓨터 정리 도구")
    p.add_argument("command", nargs="?", default="menu",
                   choices=["menu", "scan", "clean", "analyze", "system", "apps", "memory", "restore", "empty"])
    p.add_argument("--path", action="append", help="함께 검사할 폴더·드라이브 (여러 번 지정 가능)")
    p.add_argument("--min-size", type=int, default=500, metavar="MB", help="'큰 파일' 기준 (기본 500MB)")
    p.add_argument("--days", type=int, default=30, help="이 일수 넘게 손대지 않은 프로젝트·해석 작업만 정리 (기본 30)")
    p.add_argument("--download-days", type=int, default=90, help="오래된 다운로드 기준 일수 (기본 90)")
    p.add_argument("--app-days", type=int, default=180, help="안 쓰는 앱 기준 일수 (기본 180)")
    p.add_argument("--no-dupes", action="store_true", help="중복 파일 검사 생략 (더 빠름)")
    p.add_argument("--quick", action="store_true", help="진단 때 드라이브 전체 대신 홈 폴더만 검사 (더 빠름)")
    p.add_argument("--yes", action="store_true", help="임시파일·캐시만 묻지 않고 삭제 (나머지는 건너뜀)")
    p.add_argument("--pause", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--version", action="version", version=VERSION)
    return p


def main(argv=None):
    _init_console()
    opts = build_parser().parse_args(argv)
    try:
        expired = purge_expired()
        if expired:
            print(dim(f"  보관 기간({KEEP_DAYS}일)이 지난 파일 {human(expired)} 을 삭제했습니다."))
        ok = run_safely({"menu": menu, "scan": cmd_scan, "clean": cmd_clean, "analyze": cmd_analyze,
                         "system": cmd_system, "apps": cmd_apps, "memory": cmd_memory, "restore": cmd_restore,
                         "empty": cmd_empty}[opts.command], opts)
        return 0 if ok else 1
    finally:
        if opts.pause:
            try:
                input("\n  Enter 를 누르면 창을 닫습니다.")
            except (EOFError, KeyboardInterrupt):
                pass


setup_paths()

if __name__ == "__main__":
    code = 0
    try:
        code = main()
    except KeyboardInterrupt:
        print("\n  중단했습니다.")
    except BrokenPipeError:  # 출력을 head 등으로 넘겼을 때
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except OSError:
            pass
    sys.exit(code)
