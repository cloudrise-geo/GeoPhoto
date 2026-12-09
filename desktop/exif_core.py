# -*- coding: utf-8 -*-
"""
exif_core.py —— EXIF 精准打补丁引擎（Python 版）
与网页版 exif-patch.js 逻辑一致：
  只替换 GPS 子段，其余所有 EXIF 标签（拍摄参数、缩略图、XMP 等）原样保留。
"""
import struct
from datetime import datetime
# TIFF 类型 -> 字节大小
TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
# 指针类标签（偏移会变，属正常）
PTR_TAGS = {0x8769, 0x8825, 0xA005}
def _pack(fmt_char, value, little):
    return struct.pack(('<' if little else '>') + fmt_char, value)
def _deg_to_dms_rational(deg):
    """十进制度 -> [(度,1),(分,1),(秒*10000,10000)]"""
    a = abs(deg)
    d = int(a)
    mf = (a - d) * 60
    m = int(mf)
    s_num = int(round((mf - m) * 60 * 10000))
    if s_num >= 600000:
        s_num = 0
        m += 1
    if m >= 60:
        m = 0
        d += 1
    return [(d, 1), (m, 1), (s_num, 10000)]
def _ascii_bytes(s):
    out = bytearray()
    for ch in s:
        c = ord(ch)
        out.append(c if 32 <= c < 127 else 63)
    out.append(0)
    return bytes(out)
class Entry:
    """一个 IFD 条目：tag / type / count / 原始值字节"""
    __slots__ = ('tag', 'type', 'count', 'data')
    def __init__(self, tag, typ, count, data):
        self.tag = tag
        self.type = typ
        self.count = count
        self.data = data
    def clone(self):
        return Entry(self.tag, self.type, self.count, self.data)
def parse_tiff(tiff: bytes):
    """解析 TIFF 块，返回各 IFD 的条目列表与字节序"""
    if len(tiff) < 8:
        raise ValueError('TIFF 数据过短')
    little = tiff[0:2] == b'II'
    bo = '<' if little else '>'
    magic = struct.unpack(bo + 'H', tiff[2:4])[0]
    if magic != 42:
        raise ValueError('TIFF 魔数错误')
    ifd0_off = struct.unpack(bo + 'I', tiff[4:8])[0]
    def read_ifd(off):
        if off + 2 > len(tiff):
            return [], 0
        n = struct.unpack(bo + 'H', tiff[off:off + 2])[0]
        entries = []
        for i in range(n):
            e = off + 2 + i * 12
            if e + 12 > len(tiff):
                break
            tag, typ, cnt = struct.unpack(bo + 'HHI', tiff[e:e + 8])
            size = TYPE_SIZE.get(typ, 1) * cnt
            if size <= 4:
                data = tiff[e + 8:e + 8 + size]
            else:
                vo = struct.unpack(bo + 'I', tiff[e + 8:e + 12])[0]
                data = tiff[vo:vo + size] if vo + size <= len(tiff) else b''
            entries.append(Entry(tag, typ, cnt, data))
        nxt_pos = off + 2 + n * 12
        nxt = struct.unpack(bo + 'I', tiff[nxt_pos:nxt_pos + 4])[0] if nxt_pos + 4 <= len(tiff) else 0
        return entries, nxt
    def ptr_of(entries, tag):
        for en in entries:
            if en.tag == tag and len(en.data) >= 4:
                return struct.unpack(bo + 'I', en.data[:4])[0]
        return None
    ifd0, next0 = read_ifd(ifd0_off)
    exif_ifd = gps_ifd = interop_ifd = None
    p = ptr_of(ifd0, 0x8769)
    if p:
        exif_ifd, _ = read_ifd(p)
    p = ptr_of(ifd0, 0x8825)
    if p:
        gps_ifd, _ = read_ifd(p)
    if exif_ifd:
        p = ptr_of(exif_ifd, 0xA005)
        if p:
            interop_ifd, _ = read_ifd(p)
    ifd1 = None
    if next0:
        ifd1, _ = read_ifd(next0)
    return {
        'little': little,
        'ifd0': ifd0,
        'exif': exif_ifd,
        'gps': gps_ifd,
        'interop': interop_ifd,
        'ifd1': ifd1,
    }
def _ext_size(entries):
    s = 0
    for e in entries:
        n = len(e.data)
        if n > 4:
            s += n + (n % 2)
    return s
def _ifd_size(n):
    return 2 + n * 12 + 4
def build_tiff(parsed, new_gps_entries, thumb_bytes=None):
    """用解析结果重建 TIFF，GPS 用新条目，其余原样"""
    little = parsed['little']
    bo = '<' if little else '>'
    ifd0 = [e.clone() for e in parsed['ifd0']]
    exif = [e.clone() for e in parsed['exif']] if parsed['exif'] else []
    interop = [e.clone() for e in parsed['interop']] if parsed['interop'] else []
    ifd1 = [e.clone() for e in parsed['ifd1']] if parsed['ifd1'] else []
    gps = [e.clone() for e in new_gps_entries]
    # 去掉旧指针，稍后重写
    ifd0_body = [e for e in ifd0 if e.tag not in (0x8769, 0x8825)]
    exif_body = [e for e in exif if e.tag != 0xA005]
    has_exif = len(exif_body) > 0 or parsed['exif'] is not None
    has_interop = len(interop) > 0
    has_ifd1 = len(ifd1) > 0
    # 布局计算
    ifd0_count = len(ifd0_body) + 1 + (1 if has_exif else 0)
    cursor = 8
    ifd0_off = cursor
    cursor += _ifd_size(ifd0_count)
    ifd0_data_off = cursor
    cursor += _ext_size(ifd0_body)
    exif_off = exif_data_off = 0
    if has_exif:
        exif_off = cursor
        cursor += _ifd_size(len(exif_body) + (1 if has_interop else 0))
        exif_data_off = cursor
        cursor += _ext_size(exif_body)
    interop_off = interop_data_off = 0
    if has_interop:
        interop_off = cursor
        cursor += _ifd_size(len(interop))
        interop_data_off = cursor
        cursor += _ext_size(interop)
    gps_off = cursor
    cursor += _ifd_size(len(gps))
    gps_data_off = cursor
    cursor += _ext_size(gps)
    ifd1_off = ifd1_data_off = 0
    if has_ifd1:
        ifd1_off = cursor
        cursor += _ifd_size(len(ifd1))
        ifd1_data_off = cursor
        cursor += _ext_size(ifd1)
    thumb_start = cursor
    total = cursor + (len(thumb_bytes) if thumb_bytes else 0)
    out = bytearray(total)
    # TIFF 头
    out[0:2] = b'II' if little else b'MM'
    out[2:4] = _pack('H', 42, little)
    out[4:8] = _pack('I', ifd0_off, little)
    def write_ifd(entries, offset, data_offset, next_off=0, extra=None):
        all_e = list(entries)
        if extra:
            all_e.extend(extra)
        all_e.sort(key=lambda x: x.tag)
        out[offset:offset + 2] = _pack('H', len(all_e), little)
        dc = data_offset
        for i, e in enumerate(all_e):
            pos = offset + 2 + i * 12
            out[pos:pos + 2] = _pack('H', e.tag, little)
            out[pos + 2:pos + 4] = _pack('H', e.type, little)
            out[pos + 4:pos + 8] = _pack('I', e.count, little)
            n = len(e.data)
            if n <= 4:
                out[pos + 8:pos + 12] = e.data + b'\x00' * (4 - n)
            else:
                out[pos + 8:pos + 12] = _pack('I', dc, little)
                out[dc:dc + n] = e.data
                dc += n + (n % 2)
        out[offset + 2 + len(all_e) * 12:offset + 2 + len(all_e) * 12 + 4] = _pack('I', next_off, little)
    def ptr_entry(tag, value):
        return Entry(tag, 4, 1, _pack('I', value, little))
    extra0 = [ptr_entry(0x8825, gps_off)]
    if has_exif:
        extra0.append(ptr_entry(0x8769, exif_off))
    write_ifd(ifd0_body, ifd0_off, ifd0_data_off, ifd1_off if has_ifd1 else 0, extra0)
    if has_exif:
        extra_e = [ptr_entry(0xA005, interop_off)] if has_interop else None
        write_ifd(exif_body, exif_off, exif_data_off, 0, extra_e)
    if has_interop:
        write_ifd(interop, interop_off, interop_data_off, 0, None)
    write_ifd(gps, gps_off, gps_data_off, 0, None)
    if has_ifd1:
        fixed = []
        for e in ifd1:
            if e.tag == 0x0201 and len(e.data) >= 4:
                fixed.append(Entry(e.tag, e.type, e.count, _pack('I', thumb_start, little)))
            else:
                fixed.append(e)
        write_ifd(fixed, ifd1_off, ifd1_data_off, 0, None)
        if thumb_bytes:
            out[thumb_start:thumb_start + len(thumb_bytes)] = thumb_bytes
    return bytes(out)
def make_gps_entries(lat, lng, altitude=None, dt=None, little=True):
    """生成 GPS 条目"""
    lat_ref = 'N' if lat >= 0 else 'S'
    lng_ref = 'E' if lng >= 0 else 'W'
    def rat(pairs):
        b = bytearray()
        for n, d in pairs:
            b += _pack('I', n & 0xFFFFFFFF, little)
            b += _pack('I', d & 0xFFFFFFFF, little)
        return bytes(b)
    entries = [
        Entry(0x0000, 1, 4, bytes([2, 3, 0, 0])),
        Entry(0x0001, 2, 2, _ascii_bytes(lat_ref)),
        Entry(0x0002, 5, 3, rat(_deg_to_dms_rational(lat))),
        Entry(0x0003, 2, 2, _ascii_bytes(lng_ref)),
        Entry(0x0004, 5, 3, rat(_deg_to_dms_rational(lng))),
    ]
    if altitude is not None:
        entries.append(Entry(0x0005, 1, 1, bytes([1 if altitude < 0 else 0])))
        entries.append(Entry(0x0006, 5, 1, rat([(int(round(abs(altitude) * 100)), 100)])))
    now = dt or datetime.utcnow()
    entries.append(Entry(0x0007, 5, 3, rat([(now.hour, 1), (now.minute, 1), (now.second, 1)])))
    date_str = '%04d:%02d:%02d' % (now.year, now.month, now.day)
    entries.append(Entry(0x001D, 2, 11, _ascii_bytes(date_str)))
    return entries
def find_exif_segment(data: bytes):
    """在 JPEG 中定位 APP1/Exif 段，返回 (段起点, 段终点, TIFF 起点) 或 None"""
    if len(data) < 4 or data[0:2] != b'\xff\xd8':
        return None
    pos = 2
    while pos < len(data) - 1:
        if data[pos] != 0xFF:
            break
        m = data[pos + 1]
        if m in (0xDA, 0xD9):
            break
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            pos += 2
            continue
        if pos + 4 > len(data):
            break
        ln = (data[pos + 2] << 8) | data[pos + 3]
        if ln < 2:
            break
        seg_end = pos + 2 + ln
        if m == 0xE1 and data[pos + 4:pos + 10] == b'Exif\x00\x00':
            return pos, seg_end, pos + 10
        pos = seg_end
    return None
def patch_gps(jpeg: bytes, lat, lng, altitude=None, dt=None):
    """
    只改 GPS，其余全部保留。
    返回 (新字节, 模式)  模式: 'patched' | 'no-exif'
    """
    loc = find_exif_segment(jpeg)
    if not loc:
        return None, 'no-exif'
    seg_start, seg_end, tiff_start = loc
    tiff = jpeg[tiff_start:seg_end]
    parsed = parse_tiff(tiff)
    # 提取缩略图原始字节
    thumb = None
    if parsed['ifd1']:
        t_off = t_len = None
        bo = '<' if parsed['little'] else '>'
        for e in parsed['ifd1']:
            if e.tag == 0x0201 and len(e.data) >= 4:
                t_off = struct.unpack(bo + 'I', e.data[:4])[0]
            if e.tag == 0x0202 and len(e.data) >= 4:
                t_len = struct.unpack(bo + 'I', e.data[:4])[0]
        if t_off is not None and t_len is not None and t_off + t_len <= len(tiff):
            thumb = tiff[t_off:t_off + t_len]
    gps_entries = make_gps_entries(lat, lng, altitude, dt, parsed['little'])
    new_tiff = build_tiff(parsed, gps_entries, thumb)
    exif_id = b'Exif\x00\x00'
    seg_len = len(exif_id) + len(new_tiff) + 2
    if seg_len > 0xFFFF:
        raise ValueError('EXIF 数据过大')
    new_seg = b'\xff\xe1' + struct.pack('>H', seg_len) + exif_id + new_tiff
    out = jpeg[:seg_start] + new_seg + jpeg[seg_end:]
    return out, 'patched'
def read_exif_meta(jpeg: bytes):
    """读取原图拍摄时间与相机信息"""
    res = {'datetime': None, 'make': None, 'model': None, 'orientation': None}
    loc = find_exif_segment(jpeg)
    if not loc:
        return res
    _, seg_end, tiff_start = loc
    try:
        parsed = parse_tiff(jpeg[tiff_start:seg_end])
    except Exception:
        return res
    bo = '<' if parsed['little'] else '>'
    def ascii_of(entries, tag):
        for e in entries or []:
            if e.tag == tag:
                return e.data.split(b'\x00')[0].decode('ascii', 'ignore') or None
        return None
    def int_of(entries, tag):
        for e in entries or []:
            if e.tag == tag and len(e.data) >= 2:
                return struct.unpack(bo + 'H', e.data[:2])[0]
        return None
    res['make'] = ascii_of(parsed['ifd0'], 0x010F)
    res['model'] = ascii_of(parsed['ifd0'], 0x0110)
    res['orientation'] = int_of(parsed['ifd0'], 0x0112)
    res['datetime'] = ascii_of(parsed['exif'], 0x9003) or ascii_of(parsed['exif'], 0x9004) \
        or ascii_of(parsed['ifd0'], 0x0132)
    return res
def read_gps(jpeg: bytes):
    """读取已有 GPS，返回 (lat, lng) 或 None"""
    loc = find_exif_segment(jpeg)
    if not loc:
        return None
    _, seg_end, tiff_start = loc
    try:
        parsed = parse_tiff(jpeg[tiff_start:seg_end])
    except Exception:
        return None
    gps = parsed['gps']
    if not gps:
        return None
    bo = '<' if parsed['little'] else '>'
    def rats(tag):
        for e in gps:
            if e.tag == tag and len(e.data) >= 24:
                vals = []
                for i in range(3):
                    n, d = struct.unpack(bo + 'II', e.data[i * 8:i * 8 + 8])
                    vals.append(n / d if d else 0)
                return vals
        return None
    def ref(tag):
        for e in gps:
            if e.tag == tag:
                return e.data.split(b'\x00')[0].decode('ascii', 'ignore')
        return None
    la, ln = rats(0x0002), rats(0x0004)
    if not la or not ln:
        return None
    lat = la[0] + la[1] / 60 + la[2] / 3600
    lng = ln[0] + ln[1] / 60 + ln[2] / 3600
    if ref(0x0001) == 'S':
        lat = -lat
    if ref(0x0003) == 'W':
        lng = -lng
    return lat, lng