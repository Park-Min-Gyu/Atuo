# -*- coding: utf-8 -*-
"""Atuo 테스트.

정리 기능 테스트는 모두 임시 폴더 안의 '가짜 홈 폴더'(setup_paths(..., sandbox=True))에서만 실행해서
진짜 파일은 건드리지 않는다. Windows 전용 테스트는 읽기만 하는 기능(레지스트리, 휴지통 크기 등)만 부른다.

    python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["ATUO_DEBUG"] = "1"   # 오류를 삼키지 말고 테스트 실패로 드러내기
import atuo  # noqa: E402

DAY = 86400
MB = 1024 * 1024
IS_WIN = atuo.IS_WIN


def age(path, days):
    t = time.time() - days * DAY
    os.utime(str(path), (t, t))


def write(path, size=0, days=0, data=None):
    path = str(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        if data is not None:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
        elif size:
            f.write(os.urandom(size))
    age(path, days)
    return path


def read(path, mode="r"):
    with open(str(path), mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def age_tree(root, days):
    for d, dirs, files in os.walk(str(root)):
        for n in files + dirs:
            age(os.path.join(d, n), days)


def answers(*items):
    """input() 대신 쓸 함수: 준비한 답을 차례로 돌려주고, 다 쓰면 입력이 끝난 것처럼 동작한다."""
    queue = list(items)

    def fake_input(prompt=""):
        if not queue:
            raise EOFError
        return queue.pop(0)
    return fake_input


def options(*args):
    return atuo.build_parser().parse_args(["scan"] + list(args))


def make_junction(link, target):
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.returncode == 0


class Sandbox(unittest.TestCase):
    """가짜 홈 폴더 안에서 실행하는 테스트의 바탕."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="atuo-test-")
        self.home = Path(self.tmp) / "home"
        self.home.mkdir()
        atuo.setup_paths(self.home, sandbox=True)
        self.out = io.StringIO()
        self._stdout = contextlib.redirect_stdout(self.out)
        self._stdout.__enter__()

    def tearDown(self):
        self._stdout.__exit__(None, None, None)
        atuo._remove_tree(self.tmp)

    def assertGone(self, path):
        self.assertFalse(os.path.lexists(str(path)), f"{path} 가 남아 있음")

    def assertKept(self, path):
        self.assertTrue(os.path.lexists(str(path)), f"{path} 가 사라짐")


# ───────────────────────── 출력 도우미 ─────────────────────────

class TestFormat(unittest.TestCase):
    def test_human(self):
        self.assertEqual(atuo.human(0), "0 B")
        self.assertEqual(atuo.human(512), "512 B")
        self.assertEqual(atuo.human(5 * MB), "5.0 MB")
        self.assertEqual(atuo.human(3 * 1024 ** 4), "3.0 TB")

    def test_parse_size(self):
        self.assertEqual(atuo.parse_size("1.5GB"), 1500000000)
        self.assertEqual(atuo.parse_size("512MiB"), 512 * MB)
        self.assertEqual(atuo.parse_size("2.3 GB (40%)"), 2300000000)
        self.assertEqual(atuo.parse_size("0B"), 0)
        self.assertEqual(atuo.parse_size("abc"), 0)

    def test_width_and_clip(self):
        self.assertEqual(atuo.dwidth("한글ab"), 6)
        clipped = atuo.clip_left("가나다라마바사아자차", 9)
        self.assertTrue(clipped.startswith("..."))
        self.assertLessEqual(atuo.dwidth(clipped), 9)
        self.assertTrue(clipped.endswith("차"))
        self.assertLessEqual(atuo.dwidth(atuo.clip_right("가나다라마바사아자차", 9)), 9)

    def test_ago(self):
        self.assertEqual(atuo.ago(0), "알 수 없음")
        self.assertEqual(atuo.ago(time.time()), "오늘")
        self.assertEqual(atuo.ago(time.time() - 40 * DAY), "1개월 전")
        self.assertEqual(atuo.ago(time.time() - 800 * DAY), "2년 전")

    def test_kind_of(self):
        self.assertEqual(atuo.kind_of("a.MP4"), "동영상")
        self.assertEqual(atuo.kind_of("job.odb"), "해석 결과")
        self.assertEqual(atuo.kind_of("setup.msi"), "설치 파일")
        self.assertEqual(atuo.kind_of("x.unknownext"), "파일")

    def test_ask_defaults_and_korean_keys(self):
        with mock.patch("builtins.input", answers("")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(atuo.ask("?", "yn", "n"), "n")
        with mock.patch("builtins.input", answers("ㅛ")):
            self.assertEqual(atuo.ask("?", "yn", "n"), "y")
        with mock.patch("builtins.input", answers("예")):
            self.assertEqual(atuo.ask("?", "yn", "n"), "y")
        with mock.patch("builtins.input", answers("x", "s")):
            self.assertEqual(atuo.ask("?", "asn", "n"), "s")
        with mock.patch("builtins.input", answers()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(atuo.ask("?", "ynq", "n"), "q")   # 입력이 끝나면 그만두기
            self.assertEqual(atuo.ask("?", "yn", "n"), "n")    # 그만두기가 없으면 기본값


# ───────────────────────── 안전장치 ─────────────────────────

class TestProtection(Sandbox):
    def test_core_folders_are_protected(self):
        H = self.home
        for p in (H, H.parent, H / "Desktop", H / "Documents", H / "Downloads", H / "Pictures",
                  atuo.DATA_DIR, atuo.TRASH_DIR, H / ".ssh" / "id_rsa", H / "proj" / ".git" / "config",
                  H / ".aws" / "credentials"):
            self.assertTrue(atuo.is_protected(p), p)

    def test_user_files_are_not_protected(self):
        H = self.home
        for p in (H / "Documents" / "report.txt", H / "Downloads" / "setup.exe", H / ".cache" / "pip" / "x"):
            self.assertFalse(atuo.is_protected(p), p)

    def test_delete_now_refuses_protected(self):
        doc = write(self.home / "Documents" / "a.txt", 10)
        self.assertEqual(atuo.delete_now(self.home / "Documents"), 0)
        self.assertEqual(atuo.delete_now(self.home), 0)
        self.assertKept(doc)

    @unittest.skipUnless(IS_WIN, "Windows 경로 규칙")
    def test_windows_system_trees(self):
        P = atuo.P
        self.assertTrue(atuo.is_protected(P["sysroot"] / "System32" / "kernel32.dll"))
        self.assertTrue(atuo.is_protected(P["sysroot"] / "WinSxS" / "x"))
        self.assertTrue(atuo.is_protected(P["sysroot"] / "Installer" / "a.msi"))
        self.assertFalse(atuo.is_protected(P["sysroot"] / "Temp" / "x.tmp"))
        self.assertFalse(atuo.is_protected(P["sysroot"] / "SoftwareDistribution" / "Download" / "x"))
        self.assertTrue(atuo.is_protected(P["pf"] / "App" / "app.exe"))
        self.assertTrue(atuo.is_protected(P["sysdrive"] / "Recovery" / "x"))
        self.assertTrue(atuo.is_protected(P["local"] / "Kakao" / "KakaoTalk" / "users" / "x"))
        self.assertTrue(atuo.is_protected(P["programdata"] / "Package Cache" / "x"))
        self.assertFalse(atuo.is_protected(P["programdata"] / "Microsoft" / "Windows" / "WER" / "ReportQueue" / "x"))

    @unittest.skipIf(IS_WIN, "POSIX 경로 규칙")
    def test_posix_system_trees(self):
        for p in ("/usr/bin/env", "/etc/passwd", "/bin", "/var/lib/x", "/System/Library/x"):
            self.assertTrue(atuo.is_protected(p), p)


# ───────────────────────── 지우기 ─────────────────────────

class TestDelete(Sandbox):
    def test_delete_tree_with_readonly_files(self):
        d = self.home / ".cache" / "app"
        write(d / "a.bin", 4096)
        ro = write(d / "sub" / "ro.bin", 4096)
        os.chmod(ro, stat.S_IREAD)
        freed = atuo.delete_now(d)
        self.assertGreater(freed, 0)
        self.assertGone(d)

    def test_links_inside_are_not_followed(self):
        precious = write(self.home / "outside" / "precious.txt", 100)
        victim = self.home / ".cache" / "app"
        write(victim / "junk.bin", 1000)
        link = victim / "link"
        try:
            os.symlink(str(self.home / "outside"), str(link), target_is_directory=True)
        except (OSError, NotImplementedError):
            if not (IS_WIN and make_junction(link, self.home / "outside")):
                self.skipTest("링크를 만들 수 없음")
        atuo.delete_now(victim)
        self.assertGone(victim)
        self.assertKept(precious)

    @unittest.skipUnless(IS_WIN, "정션은 Windows 기능")
    def test_junction_inside_is_not_followed(self):
        precious = write(self.home / "outside" / "precious.txt", 100)
        victim = self.home / ".cache" / "app"
        write(victim / "junk.bin", 1000)
        self.assertTrue(make_junction(victim / "j", self.home / "outside"))
        self.assertTrue(atuo._is_dir_link(os.lstat(str(victim / "j"))))
        self.assertFalse(atuo._is_dir_link(os.lstat(str(victim))))
        self.assertEqual(atuo.scan_tree(victim)[1], 1)   # 정션 안의 파일은 세지 않음
        atuo.delete_now(victim)
        self.assertGone(victim)
        self.assertKept(precious)

    @unittest.skipUnless(IS_WIN, "Windows 의 260자 경로 제한")
    def test_long_paths(self):
        top = self.home / ".cache" / "app"
        deep = top
        for i in range(30):
            deep = deep / f"node_modules_{i:02d}"
        self.assertGreater(len(str(deep)), 300)
        os.makedirs(atuo._long(deep))
        with open(atuo._long(deep / "x.bin"), "wb") as f:
            f.write(os.urandom(5000))
        self.assertEqual(atuo.scan_tree(top)[1], 1)
        self.assertGreater(atuo.delete_now(top), 0)
        self.assertGone(top)

    def test_top_level_link_is_left_alone(self):
        target = write(self.home / "real" / "file.txt", 100)
        link = self.home / ".cache" / "linked"
        os.makedirs(str(link.parent), exist_ok=True)
        try:
            os.symlink(str(self.home / "real"), str(link), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("심볼릭 링크를 만들 수 없음")
        self.assertEqual(atuo.delete_now(link), 0)
        self.assertKept(target)

    def test_junk_children_age_and_skip(self):
        d = self.home / "cachedir"
        write(d / "old" / "a.bin", 1000, days=40)
        write(d / "new" / "a.bin", 1000, days=0)
        write(d / "keepme" / "a.bin", 1000, days=40)
        write(d / "oldfile.tmp", 1000, days=40)
        names = sorted(os.path.basename(p) for p, _ in atuo.junk_children(d, 30, ("keep",)))
        self.assertEqual(names, ["old", "oldfile.tmp"])
        self.assertEqual(len(atuo.junk_children(d)), 4)


# ───────────────────────── 보관함 ─────────────────────────

class TestQuarantine(Sandbox):
    def test_move_and_restore(self):
        f = write(self.home / "Videos" / "a.mp4", 5000)
        data = read(f, "rb")
        self.assertGreater(atuo.quarantine(f, "큰 파일"), 0)
        self.assertGone(f)
        items = atuo._load_index()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["root"], str(atuo.TRASH_DIR))   # 같은 드라이브의 보관함
        self.assertKept(os.path.join(atuo._item_dir(items[0]), "a.mp4"))
        with mock.patch("builtins.input", answers("1")):
            atuo.cmd_restore()
        self.assertEqual(read(f, "rb"), data)
        self.assertEqual(atuo._load_index(), [])

    def test_bundle_with_same_names(self):
        a = write(self.home / "work" / "a" / "job.res", 100)
        b = write(self.home / "work" / "b" / "job.res", 200)
        self.assertGreater(atuo.quarantine([a, b], "해석 재시작 파일", label="work"), 0)
        items = atuo._load_index()
        self.assertEqual(len(items), 1)
        self.assertEqual(sorted(f["name"] for f in items[0]["files"]), ["job (2).res", "job.res"])
        with mock.patch("builtins.input", answers("all")):
            atuo.cmd_restore()
        self.assertEqual(os.path.getsize(a), 100)
        self.assertEqual(os.path.getsize(b), 200)

    def test_restore_does_not_overwrite(self):
        f = write(self.home / "Documents" / "plan.txt", data="old")
        atuo.quarantine(f, "test")
        write(f, data="new")
        with mock.patch("builtins.input", answers("1")):
            atuo.cmd_restore()
        self.assertEqual(read(f), "new")
        restored = str(self.home / "Documents" / "plan (복구됨).txt")
        self.assertEqual(read(restored), "old")

    def test_refuses_protected_and_trash(self):
        self.assertEqual(atuo.quarantine(self.home, "x"), 0)
        self.assertEqual(atuo.quarantine(self.home / "Documents", "x"), 0)
        f = write(self.home / "a.bin", 100)
        atuo.quarantine(f, "x")
        inside = os.path.join(atuo._item_dir(atuo._load_index()[0]), "a.bin")
        self.assertEqual(atuo.quarantine(inside, "x"), 0)

    def test_purge_expired(self):
        f = write(self.home / "a.bin", 1000)
        atuo.quarantine(f, "x")
        items = atuo._load_index()
        items[0]["when"] = time.time() - (atuo.KEEP_DAYS + 1) * DAY
        atuo._save_index(items)
        folder = atuo._item_dir(items[0])
        self.assertGreater(atuo.purge_expired(), 0)
        self.assertGone(folder)
        self.assertEqual(atuo._load_index(), [])

    def test_reads_version1_index(self):
        orig = self.home / "Documents" / "old.txt"
        item = atuo.TRASH_DIR / "20240101-000000-abcdef"
        write(item / "old.txt", data="v1")
        atuo.INDEX_FILE.write_text(json.dumps([{"id": item.name, "orig": str(orig), "size": 2,
                                                "when": time.time(), "reason": "큰 파일"}]), encoding="utf-8")
        items = atuo._load_index()
        self.assertEqual(items[0]["files"][0]["name"], "old.txt")
        with mock.patch("builtins.input", answers("1")):
            atuo.cmd_restore()
        self.assertEqual(read(orig), "v1")

    def test_restore_falls_back_to_copy_across_drives(self):
        src = write(self.home / "src.bin", data="hello")
        dest = str(self.home / "dest.bin")
        real_rename = os.rename

        def fake_rename(a, b):
            if a == src:
                raise OSError(18, "Invalid cross-device link")
            return real_rename(a, b)
        with mock.patch.object(atuo.os, "rename", side_effect=fake_rename):
            atuo._move_back(src, dest)
        self.assertGone(src)
        self.assertEqual(read(dest), "hello")

    def test_empty(self):
        a = write(self.home / "a.bin", 1000)
        b = write(self.home / "b.bin", 1000)
        atuo.quarantine(a, "x")
        atuo.quarantine(b, "x")
        folders = [atuo._item_dir(it) for it in atuo._load_index()]
        with mock.patch("builtins.input", answers("y")):
            atuo.cmd_empty()
        for d in folders:
            self.assertGone(d)
        self.assertEqual(atuo._load_index(), [])


# ───────────────────────── 빌드 산출물 ─────────────────────────

class TestArtifacts(Sandbox):
    def test_rules(self):
        k = atuo.artifact_kind
        self.assertEqual(k("node_modules", {"package.json"}, "x"), "node_modules")
        self.assertIsNone(k("node_modules", {"readme.md"}, "x"))
        self.assertEqual(k("build", {"build.gradle.kts"}, "x"), "build")
        self.assertEqual(k("build", {"pubspec.yaml"}, "x"), "build")
        self.assertIsNone(k("build", {"CMakeLists.txt"}, "x"))
        self.assertEqual(k("target", {"Cargo.toml"}, "x"), "target")
        self.assertEqual(k("bin", {"App.csproj"}, "x"), "bin")
        self.assertIsNone(k("bin", {"tool.exe"}, "x"))
        self.assertEqual(k("__pycache__", set(), "x"), "__pycache__")
        self.assertEqual(k("cmake-build-debug", {"CMakeLists.txt"}, "x"), "cmake-build-debug")

    def test_venv_needs_spec_and_pyvenv_cfg(self):
        good = self.home / "p1"
        write(good / "requirements.txt", data="requests")
        write(good / ".venv" / "pyvenv.cfg", data="home = x")
        self.assertEqual(atuo.artifact_kind(".venv", {"requirements.txt", ".venv"}, str(good / ".venv")), ".venv")
        bare = self.home / "p2"
        write(bare / ".venv" / "pyvenv.cfg", data="home = x")
        self.assertIsNone(atuo.artifact_kind(".venv", {".venv"}, str(bare / ".venv")))
        fake = self.home / "p3"
        write(fake / "requirements.txt", data="x")
        write(fake / "venv" / "notes.txt", data="x")
        self.assertIsNone(atuo.artifact_kind("venv", {"requirements.txt", "venv"}, str(fake / "venv")))

    def test_stale_and_active_projects(self):
        P = self.home / "Projects"
        write(P / "old" / "package.json", data="{}")
        write(P / "old" / "node_modules" / "lib" / "a.bin", 50000)
        age_tree(P / "old", 60)
        # 최근에 src 만 고친 프로젝트: 맨 위 파일은 오래됐어도 건드리면 안 됨
        write(P / "active" / "package.json", data="{}")
        write(P / "active" / "node_modules" / "lib" / "a.bin", 50000)
        age_tree(P / "active", 90)
        write(P / "active" / "src" / "index.js", data="x", days=0)
        # 안드로이드: 모듈 폴더의 소스를 40일 전에 마지막으로 고침
        write(P / "app" / "settings.gradle", data="x", days=300)
        write(P / "app" / "app" / "build.gradle", data="x", days=300)
        write(P / "app" / "app" / "build" / "out.apk", 50000, days=45)
        write(P / "app" / "app" / "src" / "Main.java", data="x", days=40)
        r = atuo.run_scan(options("--quick", "--no-dupes"), full=False)
        stale = {os.path.relpath(a["path"], str(P)) for a in r["stale"]}
        fresh = {os.path.relpath(a["path"], str(P)) for a in r["fresh"]}
        self.assertIn(os.path.join("old", "node_modules"), stale)
        self.assertIn(os.path.join("app", "app", "build"), stale)
        self.assertNotIn(os.path.join("active", "node_modules"), stale)
        self.assertIn(os.path.join("active", "node_modules"), fresh)

    def test_installed_packages_and_python_envs_are_left_alone(self):
        # 홈 폴더에 설치한 Node.js: lib/node_modules/npm 은 프로젝트가 아니라 설치된 패키지
        npm = self.home / "tools" / "node-v20" / "lib" / "node_modules" / "npm"
        write(npm / "package.json", data="{}")
        write(npm / "node_modules" / "abbrev" / "index.js", 50000)
        # conda 와 가상환경 안의 파일은 '큰 파일'로 묻지 않음
        write(self.home / "miniconda3" / "conda-meta" / "history", data="x")
        write(self.home / "miniconda3" / "pkgs" / "big.conda", 2 * MB)
        write(self.home / "work" / "env1" / "pyvenv.cfg", data="home = x")
        write(self.home / "work" / "env1" / "lib" / "big.so", 2 * MB)
        write(self.home / "go" / "pkg" / "mod" / "cache" / "big.zip", 2 * MB)
        write(self.home / "Videos" / "big.mp4", 2 * MB)
        age_tree(self.home, 90)
        r = atuo.run_scan(options("--quick", "--no-dupes", "--min-size", "1"), full=False)
        self.assertEqual(r["stale"], [])
        self.assertEqual({os.path.basename(x["path"]) for x in r["large"]}, {"big.mp4"})

    def test_hidden_and_appdata_trees_are_ignored(self):
        ext = self.home / ".vscode" / "extensions" / "x"
        write(ext / "package.json", data="{}")
        write(ext / "node_modules" / "a.bin", 50000)
        age_tree(self.home / ".vscode", 90)
        r = atuo.run_scan(options("--quick", "--no-dupes"), full=False)
        self.assertEqual(r["stale"], [])


# ───────────────────────── 해석(CAE) 파일 ─────────────────────────

STA_OK = "Abaqus/Standard 2021\n SUMMARY OF JOB INFORMATION:\n THE ANALYSIS HAS COMPLETED SUCCESSFULLY\n"
STA_FAIL = "Abaqus/Explicit 2021\n THE ANALYSIS HAS NOT BEEN COMPLETED\n"


class TestFEA(Sandbox):
    def scan(self):
        r = atuo.run_scan(options("--quick", "--no-dupes"), full=False)
        return {os.path.relpath(p, str(self.home)) for d in r["fea"] for p, _ in d["targets"]}, r

    def job(self, folder, stem, exts, days, sta=STA_OK):
        for ext in exts:
            write(self.home / folder / f"{stem}{ext}", 1000, days)
        if sta is not None:
            write(self.home / folder / f"{stem}.sta", data=sta, days=days)

    def test_abaqus_restart_files(self):
        exts = (".odb", ".res", ".mdl", ".stt", ".prt", ".sim", ".msg", ".dat", ".inp", ".023")
        self.job("w", "old", exts, 60)
        self.job("w", "new", exts, 0)
        got, r = self.scan()
        j = lambda n: os.path.join("w", n)  # noqa: E731
        self.assertEqual(got, {j("old.res"), j("old.mdl"), j("old.stt"), j("old.prt"), j("old.sim"), j("old.023")})
        self.assertEqual(r["fea"][0]["done"], 1)

    def test_sim_is_kept_without_odb(self):
        self.job("w", "j", (".res", ".sim"), 60)
        got, _ = self.scan()
        self.assertEqual(got, {os.path.join("w", "j.res")})

    def test_running_and_failed_jobs(self):
        self.job("run", "jr", (".res", ".mdl"), 40)
        write(self.home / "run" / "jr.lck", data="", days=0)     # 지금 계산 중
        self.job("fail", "jf", (".res", ".mdl", ".odb"), 40, sta=STA_FAIL)
        write(self.home / "fail" / "jf.lck", data="", days=40)  # 오래전에 멈춘 작업의 잠금 파일
        got, r = self.scan()
        self.assertEqual(got, {os.path.join("fail", "jf.res"), os.path.join("fail", "jf.mdl")})
        self.assertEqual(r["fea"][0]["failed"], 1)

    def test_other_programs_files_are_untouched(self):
        write(self.home / "nx" / "bracket.prt", 1000, 300)             # NX 부품 파일
        write(self.home / "simulink" / "ctrl.mdl", 1000, 300)          # Simulink 모델
        write(self.home / "misc" / "data.res", 1000, 300)              # 다른 프로그램의 .res
        write(self.home / "misc" / "data.sta", data="some other status file", days=300)
        write(self.home / "misc" / "voice.rec", 1000, 300)             # 같은 이름의 .cae 가 없는 .rec
        write(self.home / "office" / "contacts.odb", days=300, data=b"PK\x03\x04" + os.urandom(1000))
        write(self.home / "office" / "contacts.res", 1000, 300)        # LibreOffice Base(.odb) 옆의 파일
        got, _ = self.scan()
        self.assertEqual(got, set())

    def test_cae_and_hypermesh_leftovers(self):
        self.job("w", "j", (".odb",), 60)
        write(self.home / "w" / "abaqus.rpy.1", 1000, 60)
        write(self.home / "w" / "abaqus.rpy", 1000, 60)                 # 지금 쓰는 기록 파일은 남김
        write(self.home / "w" / "command.tcl", days=60,
              data=b"*createmark nodes 1 all\n" + b"x" * (10 * MB + 10))
        write(self.home / "tcl" / "command.tcl", days=60,
              data=b"proc build {} {\n" + b"x" * (10 * MB + 10))           # 사람이 쓴 Tcl 스크립트
        write(self.home / "cae" / "beam.cae", 1000, 60)
        write(self.home / "cae" / "beam.rec", 1000, 60)                 # 모델의 오래된 복구 파일
        write(self.home / "cae" / "abaqus.rpy.7", 1000, 60)
        got, _ = self.scan()
        self.assertEqual(got, {os.path.join("w", "abaqus.rpy.1"), os.path.join("w", "command.tcl"),
                               os.path.join("cae", "beam.rec"), os.path.join("cae", "abaqus.rpy.7")})

    def test_lsdyna_and_ansys(self):
        write(self.home / "dyna" / "d3plot", 1000, 60)
        write(self.home / "dyna" / "d3dump01", 1000, 60)
        write(self.home / "dyna2" / "d3dump01", 1000, 60)              # d3plot 이 없으면 LS-DYNA 폴더인지 모름
        for ext in (".rst", ".esav", ".full", ".r001", ".db"):
            write(self.home / "ans" / f"file{ext}", 1000, 60)
        write(self.home / "ans2" / "file.esav", 1000, 60)                # 결과 파일이 없으면 그대로
        got, _ = self.scan()
        self.assertEqual(got, {os.path.join("dyna", "d3dump01"), os.path.join("ans", "file.esav"),
                               os.path.join("ans", "file.full"), os.path.join("ans", "file.r001")})


# ───────────────────────── 중복 파일 ─────────────────────────

class TestDupes(Sandbox):
    def test_groups_keep_oldest(self):
        same = os.urandom(MB + 100)
        a = write(self.home / "Pictures" / "trip.jpg", data=same, days=100)
        b = write(self.home / "Documents" / "trip (1).jpg", data=same, days=10)
        write(self.home / "Documents" / "other.jpg", MB + 100, days=10)  # 크기만 같고 내용이 다름
        r = atuo.run_scan(options("--quick"), full=False)
        self.assertEqual(len(r["dupes"]), 1)
        self.assertEqual(os.path.normcase(r["dupes"][0]["keep"]), os.path.normcase(a))
        self.assertEqual([os.path.normcase(p) for p in r["dupes"][0]["extra"]], [os.path.normcase(b)])

    def test_hard_links_are_not_dupes(self):
        a = write(self.home / "Documents" / "a.bin", data=os.urandom(MB + 100), days=30)
        b = str(self.home / "Pictures" / "a-link.bin")
        os.makedirs(os.path.dirname(b))
        os.link(a, b)  # 같은 내용을 두 이름이 같이 씀: 하나를 치워도 공간이 늘지 않음
        self.assertTrue(atuo._hardlinked(a))
        self.assertEqual(atuo.find_dupes({MB + 100: [(a, 1.0), (b, 2.0)]}), [])
        c = write(self.home / "Music" / "c.bin", data=read(a, "rb"), days=10)
        self.assertFalse(atuo._hardlinked(c))

    def test_files_in_code_repos_are_not_dupes(self):
        same = os.urandom(MB + 100)
        write(self.home / "Projects" / "repo" / ".git" / "HEAD", data="ref")
        write(self.home / "Projects" / "repo" / "assets" / "a.png", data=same, days=30)
        write(self.home / "Projects" / "repo" / "assets" / "b.png", data=same, days=30)
        r = atuo.run_scan(options("--quick"), full=False)
        self.assertEqual(r["dupes"], [])


# ───────────────────────── 검사와 보고서 ─────────────────────────

def build_home(home):
    """여러 종류가 섞인 가짜 홈 폴더."""
    H = Path(home)
    if IS_WIN:
        write(atuo.P["local"] / "pip" / "Cache" / "http" / "a", 30000, 5)
        write(atuo.P["temp"] / "old.tmp", 20000, 5)
        write(atuo.P["temp"] / "fresh.tmp", 20000, 0)
        write(atuo.P["local"] / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "Cache_Data" / "f", 30000)
        write(atuo.P["local"] / "Google" / "Chrome" / "User Data" / "Default" / "Bookmarks", data="{}")
        write(atuo.P["local"] / "Kakao" / "KakaoTalk" / "users" / "chat_data" / "db", 30000)
    elif atuo.IS_MAC:
        write(atuo.P["lib"] / "Caches" / "pip" / "http" / "a", 30000, 5)
        write(atuo.P["lib"] / "Caches" / "com.apple.Safari" / "x", 30000, 5)   # Apple 기본 앱 캐시
        write(atuo.P["cache"] / "huggingface" / "token", data="secret", days=5)
        write(atuo.P["cache"] / "huggingface" / "hub" / "models--x" / "blob", 30000, 5)
    else:
        write(atuo.P["cache"] / "pip" / "http" / "a", 30000, 5)
        write(atuo.P["cache"] / "huggingface" / "token", data="secret", days=5)
        write(atuo.P["cache"] / "huggingface" / "hub" / "models--x" / "blob", 30000, 5)
    write(H / ".gradle" / "caches" / "modules-2" / "x.jar", 30000, 3)
    write(H / "Downloads" / "setup_old.exe", 20000, 120)
    write(H / "Downloads" / "new.zip", 20000, 1)
    write(H / "Documents" / "카카오톡 받은 파일" / "old.jpg", 20000, 100)
    write(H / "Videos" / "lecture.mp4", 2 * MB, 400)
    write(H.parent / "_sys" / "Windows" / "System32" / "kernel32.dll", 30000)
    write(H.parent / "_sys" / "pagefile.sys", 30000)


class TestScan(Sandbox):
    def test_quick_scan_finds_things(self):
        build_home(self.home)
        r = atuo.run_scan(options("--quick", "--min-size", "1"), full=False)
        keys = {s["spot"].key for s in atuo.spots_of(r, "junk", "dev")}
        if IS_WIN:
            self.assertIn("temp", keys)
            self.assertIn("pip", keys)
            self.assertIn("br-chrome.exe", keys)
            temp = [s for s in r["spots"] if s["spot"].key == "temp"][0]
            self.assertEqual([os.path.basename(p) for p, _ in temp["targets"]], ["old.tmp"])
            chrome = [s for s in r["spots"] if s["spot"].key == "br-chrome.exe"][0]
            self.assertTrue(all("Bookmarks" not in p for p, _ in chrome["targets"]))
        else:
            key = "caches" if atuo.IS_MAC else "cache"
            self.assertIn(key, keys)
            cache = [s for s in r["spots"] if s["spot"].key == key][0]
            self.assertEqual([os.path.basename(p) for p, _ in cache["targets"]], ["pip"])
            hf = [s for s in r["spots"] if s["spot"].key == "hf"][0]
            self.assertEqual([os.path.basename(p) for p, _ in hf["targets"]], ["hub"])   # 로그인 정보는 남김
        self.assertIn("gradle", keys)
        self.assertEqual([os.path.basename(x["path"]) for x in r["downloads"]], ["setup_old.exe"])
        self.assertEqual([os.path.basename(x["path"]) for x in r["kakao"]], ["old.jpg"])
        self.assertEqual([os.path.basename(x["path"]) for x in r["large"]], ["lecture.mp4"])

    def test_full_scan_and_report(self):
        build_home(self.home)
        opts = options("--min-size", "1")
        r = atuo.run_scan(opts, full=True)
        self.assertTrue(r["full"])
        self.assertIn(atuo._norm(Path(self.tmp) / "_sys"), r["an"].roots)
        self.assertIn(atuo._norm(self.home), r["an"].roots)
        path = atuo.save_report(r, opts)
        self.assertIsNotNone(path)
        text = Path(path).read_text(encoding="utf-8")
        for title in ("드라이브", "공간을 많이 차지하는 곳", "임시파일", "요약"):
            self.assertIn(title, text)
        self.assertNotIn("\x1b[", text)

    def test_get_scan_reuses_recent_full_scan(self):
        opts = options()
        full = atuo.run_scan(opts, full=True)
        self.assertIs(atuo.get_scan(opts, full=False), full)

    def test_clean_yes_only_removes_junk(self):
        build_home(self.home)
        with mock.patch("builtins.input", answers()):
            atuo.main(["clean", "--yes", "--min-size", "1"])
        if IS_WIN:
            self.assertGone(atuo.P["temp"] / "old.tmp")
            self.assertKept(atuo.P["temp"] / "fresh.tmp")
            self.assertKept(atuo.P["local"] / "Google" / "Chrome" / "User Data" / "Default" / "Bookmarks")
            self.assertKept(atuo.P["local"] / "Kakao" / "KakaoTalk" / "users" / "chat_data" / "db")
        elif atuo.IS_MAC:
            self.assertGone(atuo.P["lib"] / "Caches" / "pip")
            self.assertKept(atuo.P["lib"] / "Caches" / "com.apple.Safari" / "x")
            self.assertKept(atuo.P["cache"] / "huggingface" / "token")
        else:
            self.assertGone(atuo.P["cache"] / "pip")
            self.assertKept(atuo.P["cache"] / "huggingface" / "token")
        self.assertKept(self.home / ".gradle" / "caches" / "modules-2" / "x.jar")   # 개발 캐시는 물어본 뒤에만
        self.assertKept(self.home / "Downloads" / "setup_old.exe")
        self.assertKept(self.home / "Videos" / "lecture.mp4")

    def test_clean_interactive_moves_user_files_to_trash(self):
        build_home(self.home)
        # 임시파일 삭제(y) → 큰 파일 보관(y) → 오래된 다운로드 전부(a) → 카카오 건너뜀(n) → 보관함은 그대로(n)
        with mock.patch("builtins.input", answers("y", "y", "a", "n", "n")):
            atuo.main(["clean", "--min-size", "1", "--no-dupes"])
        self.assertGone(self.home / "Videos" / "lecture.mp4")
        self.assertGone(self.home / "Downloads" / "setup_old.exe")
        self.assertKept(self.home / "Downloads" / "new.zip")
        self.assertKept(self.home / "Documents" / "카카오톡 받은 파일" / "old.jpg")
        self.assertKept(self.home / ".gradle" / "caches" / "modules-2" / "x.jar")
        reasons = sorted(it["reason"] for it in atuo._load_index())
        self.assertEqual(reasons, ["오래된 다운로드", "큰 파일"])

    def test_cli_commands_run(self):
        with mock.patch("builtins.input", answers()):
            atuo.main(["scan", "--quick", "--no-dupes"])
            atuo.main(["restore"])
            atuo.main(["empty"])
            atuo.main(["memory"])
        self.assertIn("보관함이 비어 있습니다", self.out.getvalue())


class TestHotspots(Sandbox):
    def test_drills_into_dominant_folder(self):
        H = self.home
        write(H / "Documents" / "sim" / "results" / "big.odb", 3 * MB)
        write(H / "Documents" / "sim" / "note.txt", 100)
        write(H / "Videos" / "movie.mp4", 2 * MB)
        an = atuo.Analyzer(record_min=1)
        atuo.walk([(str(H), 1)], an)
        label = atuo.Labeler({"spots": [], "fea": [], "stale": []})
        hot = atuo.hotspots(an, label, min_size=MB)
        paths = [os.path.relpath(p, str(H)) for p, _, _, _ in hot]
        self.assertIn(os.path.join("Documents", "sim", "results"), paths)
        self.assertIn("Videos", paths)   # 사용자 폴더에 바로 있는 파일들

    def test_labeler_inside(self):
        spot = atuo.Spot("t", "테스트 캐시", [self.home / "app" / "cache"])
        write(self.home / "app" / "cache" / "x" / "a.bin", 60 * MB // 10)
        r = {"spots": [atuo.scan_spot(spot)], "fea": [], "stale": []}
        label = atuo.Labeler(r)
        self.assertEqual(label(self.home / "app" / "cache")[0], "테스트 캐시")
        self.assertEqual(label.inside(self.home / "app", limit=5), [])   # 50MB 보다 작으면 안내하지 않음
        write(self.home / "app" / "cache" / "y" / "b.bin", 50 * MB)
        r = {"spots": [atuo.scan_spot(spot)], "fea": [], "stale": []}
        inner = atuo.Labeler(r).inside(self.home / "app")
        self.assertEqual(inner[0][0], "테스트 캐시")


# ───────────────────────── Windows 실제 환경 (읽기만 함) ─────────────────────────

@unittest.skipUnless(IS_WIN, "Windows 전용")
class TestWindowsReadOnly(unittest.TestCase):
    def setUp(self):
        atuo.setup_paths()

    def tearDown(self):
        atuo.setup_paths()

    def test_paths_and_catalog(self):
        d = atuo.user_dirs()
        self.assertTrue(os.path.isabs(str(d["downloads"])))
        for spot in atuo.catalog():
            spot.existing()
        self.assertTrue(atuo.is_protected(atuo.P["sysroot"] / "System32"))
        self.assertTrue(atuo.is_protected("C:\\"))

    def test_system_queries(self):
        self.assertTrue(any(name == os.environ.get("SystemDrive", "C:") for name, _, _ in atuo.drives()))
        size, count = atuo.recycle_bin_info()
        self.assertTrue(size is None or size >= 0)
        self.assertGreater(atuo.ram_total(), 0)
        self.assertIsInstance(atuo.is_admin(), bool)
        self.assertIsInstance(atuo.reboot_pending(), bool)
        self.assertIsInstance(atuo._root_files(), dict)
        self.assertTrue(any(n.startswith("python") for n in atuo.running_processes()))
        self.assertTrue(os.path.isfile(atuo.sys32("cmd.exe")))

    def test_registry_readers(self):
        self.assertIsInstance(atuo._win_last_runs(), dict)
        apps = atuo._apps_windows()
        self.assertIsInstance(apps, list)
        for a in apps[:20]:
            self.assertIn("name", a)
            self.assertIn("uninstall", a)
        import winreg
        names = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, atuo.VC_KEY, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                i = 0
                while True:
                    try:
                        names.append(winreg.EnumKey(k, i))
                    except OSError:
                        break
                    i += 1
        except OSError:
            pass
        print("\n  디스크 정리 항목:", len(names), "개, 허용 목록과 겹침:", sorted(set(names) & atuo.CLEANMGR_SAFE))
        self.assertNotIn("Downloads Folder", atuo.CLEANMGR_SAFE)
        self.assertNotIn("Recycle Bin", atuo.CLEANMGR_SAFE)

    def test_restore_points_query(self):
        used, count = atuo.shadow_info()
        self.assertGreaterEqual(used, 0)
        self.assertGreaterEqual(count, 0)

    def test_powershell(self):
        self.assertEqual(atuo.powershell("Write-Output 'ok'")[1].strip(), "ok")
        rows = atuo.ps_json("Get-Date | Select-Object Year")
        self.assertEqual(rows[0]["Year"], time.localtime().tm_year)

    def test_fix_uninstall(self):
        f = atuo._fix_uninstall
        guid = "{12345678-1234-1234-1234-123456789ABC}"
        self.assertEqual(f(f"MsiExec.exe /I{guid}"), f"MsiExec.exe /X{guid}")
        self.assertEqual(f(f"C:\\Windows\\System32\\MsiExec.exe /I{guid}"),
                         f"C:\\Windows\\System32\\MsiExec.exe /X{guid}")
        self.assertEqual(f('"C:\\x y\\u.exe" /S'), '"C:\\x y\\u.exe" /S')

    def test_run_uninstaller_waits_and_passes_arguments(self):
        tmp = tempfile.mkdtemp(prefix="atuo-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        out = os.path.join(tmp, "ran.txt")
        atuo.run_uninstaller(f'"{sys.executable}" -c "open(r\'{out}\', \'w\').write(\'x\')"')
        self.assertTrue(os.path.isfile(out))  # start /wait 가 끝날 때까지 기다렸는지


if __name__ == "__main__":
    unittest.main(verbosity=2)
