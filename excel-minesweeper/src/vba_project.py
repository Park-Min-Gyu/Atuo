"""VBA 소스 텍스트로 vbaProject.bin 을 만드는 모듈 (엑셀 없이 .xlsm 빌드용).

공개 규격 [MS-OVBA](VBA 프로젝트)와 [MS-CFB](OLE 복합 파일)를 따른다.
컴파일된 p-code 는 넣지 않고 소스만 저장하므로, 엑셀이 파일을 처음 열 때
_VBA_PROJECT 의 버전값(0xFFFF)을 보고 소스에서 다시 컴파일한다.
"""
import struct
import uuid
from dataclasses import dataclass

DOC_WORKBOOK = "0{00020819-0000-0000-C000-000000000046}"
DOC_SHEET = "0{00020820-0000-0000-C000-000000000046}"

REFERENCES = [
    ("stdole", r"*\G{00020430-0000-0000-C000-000000000046}#2.0#0#"
               r"C:\Windows\System32\stdole2.tlb#OLE Automation"),
    ("Office", r"*\G{2DF8D04C-5BFA-101B-BDE5-00AA0044DE52}#2.0#0#"
               r"C:\Program Files\Common Files\Microsoft Shared\OFFICE16\MSO.DLL"
               r"#Microsoft Office 16.0 Object Library"),
]


@dataclass
class Module:
    name: str
    code: str
    doc_base: str | None = None  # 시트/통합문서 모듈이면 DOC_* 값

    def source(self) -> bytes:
        head = [f'Attribute VB_Name = "{self.name}"']
        if self.doc_base:
            head += [
                f'Attribute VB_Base = "{self.doc_base}"',
                "Attribute VB_GlobalNameSpace = False",
                "Attribute VB_Creatable = False",
                "Attribute VB_PredeclaredId = True",
                "Attribute VB_Exposed = True",
                "Attribute VB_TemplateDerived = False",
                "Attribute VB_Customizable = True",
            ]
        lines = head + self.code.rstrip().splitlines()
        # 소스는 ASCII 로 제한: 한글 문자열은 시트에 두어야 PC 언어 설정과 무관하게 안전하다.
        return ("\r\n".join(lines) + "\r\n").encode("ascii")


# ---------------------------------------------------------------- 압축 (MS-OVBA 2.4.1)
def compress(data: bytes) -> bytes:
    out = bytearray(b"\x01")
    for start in range(0, len(data), 4096):
        chunk = data[start:start + 4096]
        body = _compress_chunk(chunk)
        if len(body) > 4096:
            body = chunk.ljust(4096, b"\x00")
            header = 0x3000 | (len(body) + 2 - 3)
        else:
            header = 0xB000 | (len(body) + 2 - 3)
        out += struct.pack("<H", header) + body
    return bytes(out)


def _compress_chunk(chunk: bytes) -> bytes:
    out, pos = bytearray(), 0
    while pos < len(chunk):
        flags, tokens = 0, bytearray()
        for bit in range(8):
            if pos >= len(chunk):
                break
            off_bits = max(4, (pos - 1).bit_length()) if pos else 4
            max_len = (0xFFFF >> off_bits) + 3
            best_len, best_off = 0, 0
            limit = min(max_len, len(chunk) - pos)
            length = 3
            while length <= limit:
                # 겹치는 복사도 허용되므로 pos+length-1 까지 검색
                found = chunk.rfind(chunk[pos:pos + length], 0, pos + length - 1)
                if found < 0:
                    break
                best_len, best_off = length, pos - found
                length += 1
            if best_len >= 3:
                flags |= 1 << bit
                tokens += struct.pack("<H", ((best_off - 1) << (16 - off_bits)) | (best_len - 3))
                pos += best_len
            else:
                tokens.append(chunk[pos])
                pos += 1
        out.append(flags)
        out += tokens
    return bytes(out)


# ---------------------------------------------------------------- 보호 상태 암호화 (2.4.3)
def _encrypt(data: bytes, project_id: str, seed: int) -> str:
    key = sum(project_id.encode("ascii")) & 0xFF
    out = [seed, seed ^ 2, seed ^ key]
    enc1, enc2, plain = out[2], out[1], key
    stream = bytes([7] * ((seed & 6) // 2)) + struct.pack("<I", len(data)) + data
    for value in stream:
        enc = value ^ ((enc2 + plain) & 0xFF)
        out.append(enc)
        enc2, enc1, plain = enc1, enc, value
    return "".join(f"{b:02X}" for b in out)


# ---------------------------------------------------------------- 스트림
def _rec(rec_id: int, payload: bytes) -> bytes:
    return struct.pack("<HI", rec_id, len(payload)) + payload


def _dir_stream(name: str, modules: list[Module]) -> bytes:
    u32 = lambda v: struct.pack("<I", v)
    u16 = lambda v: struct.pack("<H", v)
    out = _rec(0x01, u32(1)) + _rec(0x02, u32(0x409)) + _rec(0x14, u32(0x409))
    out += _rec(0x03, u16(1252)) + _rec(0x04, name.encode("ascii"))
    out += _rec(0x05, b"") + _rec(0x40, b"")
    out += _rec(0x06, b"") + _rec(0x3D, b"")
    out += _rec(0x07, u32(0)) + _rec(0x08, u32(0))
    out += struct.pack("<HIIH", 0x09, 4, 1361024421, 6)
    out += _rec(0x0C, b"") + _rec(0x3C, b"")
    for ref_name, libid in REFERENCES:
        lib = libid.encode("ascii")
        out += _rec(0x16, ref_name.encode("ascii")) + _rec(0x3E, ref_name.encode("utf-16-le"))
        out += _rec(0x0D, struct.pack("<I", len(lib)) + lib + b"\x00" * 6)
    out += _rec(0x0F, u16(len(modules))) + _rec(0x13, u16(0xFFFF))
    for m in modules:
        a, w = m.name.encode("ascii"), m.name.encode("utf-16-le")
        out += _rec(0x19, a) + _rec(0x47, w) + _rec(0x1A, a) + _rec(0x32, w)
        out += _rec(0x1C, b"") + _rec(0x48, b"")
        out += _rec(0x31, u32(0)) + _rec(0x1E, u32(0)) + _rec(0x2C, u16(0xFFFF))
        out += _rec(0x22 if m.doc_base else 0x21, b"") + _rec(0x2B, b"")
    return out + _rec(0x10, b"")


def _project_stream(name: str, modules: list[Module], project_id: str) -> bytes:
    lines = [f'ID="{project_id}"']
    for m in modules:
        lines.append(f"Document={m.name}/&H00000000" if m.doc_base else f"Module={m.name}")
    lines += [
        f'Name="{name}"', 'HelpContextID="0"', 'VersionCompatible32="393222000"',
        f'CMG="{_encrypt(bytes(4), project_id, 0x9A)}"',   # 보호 없음
        f'DPB="{_encrypt(bytes(1), project_id, 0x34)}"',   # 암호 없음
        f'GC="{_encrypt(bytes([0xFF]), project_id, 0xCE)}"',  # 프로젝트 표시
        "", "[Host Extender Info]",
        "&H00000001={3832D640-CF90-11CF-8E43-00A0C911005A};VBE;&H00000000",
        "", "[Workspace]",
    ]
    lines += [f"{m.name}=0, 0, 0, 0, C" for m in modules]
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def build(modules: list[Module], name: str = "VBAProject") -> bytes:
    # 같은 소스면 항상 같은 파일이 나오도록 ID 를 소스에서 유도한다.
    blob = b"".join(m.source() for m in modules).decode("ascii")
    project_id = "{" + str(uuid.uuid5(uuid.NAMESPACE_OID, blob)).upper() + "}"
    wm = b"".join(m.name.encode("ascii") + b"\0" + m.name.encode("utf-16-le") + b"\0\0"
                  for m in modules) + b"\0\0"
    vba = {m.name: compress(m.source()) for m in modules}
    vba["_VBA_PROJECT"] = b"\xCC\x61\xFF\xFF\x00\x00\x00"
    vba["dir"] = compress(_dir_stream(name, modules))
    return write_cfb({
        "VBA": vba,
        "PROJECT": _project_stream(name, modules, project_id),
        "PROJECTwm": wm,
    })


# ---------------------------------------------------------------- OLE 복합 파일 (MS-CFB v3)
FREE, END, FATSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD


def write_cfb(tree: dict) -> bytes:
    entries = [dict(name="Root Entry", type=5, left=FREE, right=FREE, child=FREE, color=1, data=b"")]

    def add_children(parent: int, items: dict):
        ids = {}
        for key, value in items.items():
            ids[key] = len(entries)
            is_dir = isinstance(value, dict)
            entries.append(dict(name=key, type=1 if is_dir else 2, left=FREE, right=FREE,
                                child=FREE, color=1, data=b"" if is_dir else value))
        order = sorted(items, key=lambda k: (len(k), k.upper()))
        full = (len(order) + 1).bit_length() - 1  # 꽉 찬 층까지는 검정, 그 아래는 빨강

        def link(lo, hi, depth):
            if lo >= hi:
                return FREE
            mid = (lo + hi) // 2
            e = entries[ids[order[mid]]]
            e["color"] = 1 if depth < full else 0
            e["left"], e["right"] = link(lo, mid, depth + 1), link(mid + 1, hi, depth + 1)
            return ids[order[mid]]

        entries[parent]["child"] = link(0, len(order), 0)
        for key, value in items.items():
            if isinstance(value, dict):
                add_children(ids[key], value)

    add_children(0, tree)

    sectors, fat = [], []

    def put(data: bytes) -> int:
        if not data:
            return END
        first, n = len(sectors), (len(data) + 511) // 512
        for i in range(n):
            sectors.append(data[i * 512:(i + 1) * 512].ljust(512, b"\0"))
            fat.append(first + i + 1 if i < n - 1 else END)
        return first

    mini, minifat = bytearray(), []
    for e in entries:
        e["start"], e["size"] = (END if e["type"] == 2 else 0), len(e["data"])
        if e["type"] == 2 and e["data"]:
            if len(e["data"]) < 4096:
                first, n = len(minifat), (len(e["data"]) + 63) // 64
                minifat += [first + i + 1 for i in range(n - 1)] + [END]
                mini += e["data"].ljust(n * 64, b"\0")
                e["start"] = first
            else:
                e["start"] = put(e["data"])
    entries[0]["start"], entries[0]["size"] = put(bytes(mini)), len(mini)

    n_minifat = (len(minifat) + 127) // 128
    minifat += [FREE] * (n_minifat * 128 - len(minifat))
    minifat_start = put(struct.pack(f"<{len(minifat)}I", *minifat))

    directory = b""
    for e in entries:
        raw = e["name"].encode("utf-16-le") + b"\0\0"
        directory += raw.ljust(64, b"\0") + struct.pack(
            "<HBBIII16sIQQIQ", len(raw), e["type"], e["color"], e["left"], e["right"], e["child"],
            b"", 0, 0, 0, e["start"], e["size"])
    while len(directory) % 512:
        directory += bytes(64) + struct.pack("<HBBIII16sIQQIQ", 0, 0, 0, FREE, FREE, FREE,
                                             b"", 0, 0, 0, 0, 0)
    dir_start = put(directory)

    n_fat = 1
    while (len(sectors) + n_fat + 127) // 128 > n_fat:
        n_fat += 1
    fat_start = len(sectors)
    fat += [FATSECT] * n_fat
    fat += [FREE] * (n_fat * 128 - len(fat))
    for i in range(n_fat):
        sectors.append(struct.pack("<128I", *fat[i * 128:(i + 1) * 128]))

    difat = [fat_start + i for i in range(n_fat)]
    header = struct.pack("<8s16sHHHHH6sIIIIIIIII", b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1", b"",
                         0x3E, 3, 0xFFFE, 9, 6, b"", 0, n_fat, dir_start, 0, 4096,
                         minifat_start, n_minifat, END, 0)
    header += struct.pack("<109I", *(difat + [FREE] * (109 - n_fat)))
    return header + b"".join(sectors)
