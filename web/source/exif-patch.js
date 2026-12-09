/**
 * exif-patch.js —— EXIF 精准编辑引擎
 *
 * 目标：只修改 GPS 信息，其余所有 EXIF 标签（光圈/快门/ISO/镜头/缩略图等）
 * 以及 XMP/IPTC/ICC 等其它 APP 段全部原样保留。
 *
 * 实现思路：
 *   1. 解析原图 APP1(Exif) 的 TIFF 结构，读出 IFD0 / ExifIFD / InteropIFD / IFD1 全部条目
 *   2. 用「原始字节」形式保存每个条目的值（不解释语义，避免精度损失）
 *   3. 重建 TIFF：只把 GPS IFD 换成新的，其余条目按原值重新排布
 *   4. 替换 APP1 段，其它段（APP0/XMP/IPTC/ICC/图像数据）原样拷贝
 */
(function (global) {
  'use strict';
  const TYPE_SIZE = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8 };
  function u16(v, little) {
    return little ? [v & 0xff, (v >> 8) & 0xff] : [(v >> 8) & 0xff, v & 0xff];
  }
  function u32(v, little) {
    v = v >>> 0;
    return little
      ? [v & 0xff, (v >> 8) & 0xff, (v >> 16) & 0xff, (v >>> 24) & 0xff]
      : [(v >>> 24) & 0xff, (v >> 16) & 0xff, (v >> 8) & 0xff, v & 0xff];
  }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function asciiBytes(str) {
    const out = [];
    for (let i = 0; i < str.length; i++) {
      const c = str.charCodeAt(i);
      out.push(c >= 32 && c < 127 ? c : 63);
    }
    out.push(0);
    return out;
  }
  function degToDmsRational(deg) {
    const abs = Math.abs(deg);
    let d = Math.floor(abs);
    let mFloat = (abs - d) * 60;
    let m = Math.floor(mFloat);
    let sNum = Math.round((mFloat - m) * 60 * 10000);
    if (sNum >= 600000) { sNum = 0; m += 1; }
    if (m >= 60) { m = 0; d += 1; }
    return [[d, 1], [m, 1], [sNum, 10000]];
  }
  function ratBytes(pairs, little) {
    const out = [];
    for (const [n, d] of pairs) {
      out.push(...u32(n >>> 0, little), ...u32(d >>> 0, little));
    }
    return out;
  }
  /* ================= 解析 TIFF ================= */
  /**
   * 解析 TIFF 块，返回所有 IFD 的条目（值以原始字节保存）。
   * @param {Uint8Array} tiff  TIFF 块（从字节序标记开始）
   */
  function parseTiff(tiff) {
    const dv = new DataView(tiff.buffer, tiff.byteOffset, tiff.byteLength);
    const little = dv.getUint16(0) === 0x4949;
    const r16 = (o) => dv.getUint16(o, little);
    const r32 = (o) => dv.getUint32(o, little);
    if (r16(2) !== 42) throw new Error('TIFF 魔数错误');
    const ifd0Offset = r32(4);
    function readIFD(offset) {
      const count = r16(offset);
      const entries = [];
      for (let i = 0; i < count; i++) {
        const e = offset + 2 + i * 12;
        const tag = r16(e);
        const type = r16(e + 2);
        const num = r32(e + 4);
        const size = (TYPE_SIZE[type] || 1) * num;
        let valueBytes;
        if (size <= 4) {
          valueBytes = tiff.slice(e + 8, e + 8 + size);
        } else {
          const vo = r32(e + 8);
          valueBytes = tiff.slice(vo, vo + size);
        }
        entries.push({ tag, type, count: num, data: valueBytes });
      }
      const nextOffset = r32(offset + 2 + count * 12);
      return { entries, nextOffset };
    }
    const ifd0 = readIFD(ifd0Offset);
    // 找 ExifIFD / GPS / Interop 指针
    function findPtr(entries, tag) {
      for (const en of entries) {
        if (en.tag === tag && en.data.length >= 4) {
          return (en.data[0] | (en.data[1] << 8) | (en.data[2] << 16) | (en.data[3] << 24)) >>> 0;
        }
      }
      return null;
    }
    let exifIfd = null, gpsIfd = null, interopIfd = null;
    // 指针值需按字节序解析
    function ptrValue(entries, tag) {
      for (const en of entries) {
        if (en.tag === tag && en.data.length >= 4) {
          const d = en.data;
          return little
            ? (d[0] | (d[1] << 8) | (d[2] << 16) | (d[3] << 24)) >>> 0
            : ((d[0] << 24) | (d[1] << 16) | (d[2] << 8) | d[3]) >>> 0;
        }
      }
      return null;
    }
    const exifPtr = ptrValue(ifd0.entries, 0x8769);
    const gpsPtr = ptrValue(ifd0.entries, 0x8825);
    if (exifPtr) exifIfd = readIFD(exifPtr);
    if (gpsPtr) gpsIfd = readIFD(gpsPtr);
    if (exifIfd) {
      const io = ptrValue(exifIfd.entries, 0xA005);
      if (io) interopIfd = readIFD(io);
    }
    // IFD1（缩略图）
    let ifd1 = null;
    if (ifd0.nextOffset) ifd1 = readIFD(ifd0.nextOffset);
    return { little, ifd0, exifIfd, gpsIfd, interopIfd, ifd1 };
  }
  /* ================= 构建 TIFF ================= */
  /**
   * 用解析结果重建 TIFF，GPS IFD 使用新条目。
   * @param {Object} parsed  parseTiff 的结果
   * @param {Array}  newGpsEntries  新的 GPS 条目 [{tag,type,count,data}]
   * @param {Uint8Array} thumbnailData  原缩略图字节（可能为 null）
   */
  function buildTiff(parsed, newGpsEntries) {
    const little = parsed.little;
    // 深拷贝条目，避免修改原对象
    const clone = (entries) => entries.map(e => ({
      tag: e.tag, type: e.type, count: e.count, data: e.data
    }));
    const ifd0Entries = clone(parsed.ifd0.entries);
    const exifEntries = parsed.exifIfd ? clone(parsed.exifIfd.entries) : [];
    const interopEntries = parsed.interopIfd ? clone(parsed.interopIfd.entries) : [];
    const ifd1Entries = parsed.ifd1 ? clone(parsed.ifd1.entries) : [];
    const gpsEntries = newGpsEntries.map(e => ({
      tag: e.tag, type: e.type, count: e.count, data: e.data
    }));
    // 移除旧的指针条目，稍后重新写入
    const stripPtr = (arr, tags) => arr.filter(e => tags.indexOf(e.tag) === -1);
    const ifd0NoPtr = stripPtr(ifd0Entries, [0x8769, 0x8825]);
    const exifNoPtr = stripPtr(exifEntries, [0xA005]);
    // 计算各 IFD 大小
    const ifdSize = (n) => 2 + n * 12 + 4;
    const extSize = (entries) => {
      let s = 0;
      for (const e of entries) {
        const sz = e.data.length;
        if (sz > 4) s += sz + (sz % 2);
      }
      return s;
    };
    // 布局顺序：IFD0 → IFD0数据 → ExifIFD → Exif数据 → InteropIFD → Interop数据
    //          → GPS IFD → GPS数据 → IFD1 → IFD1数据 → 缩略图
    const hasExif = exifNoPtr.length > 0 || exifPtrNeeded(parsed);
    function exifPtrNeeded(p) { return !!p.exifIfd; }
    const hasInterop = interopEntries.length > 0;
    const hasIfd1 = ifd1Entries.length > 0;
    // IFD0 条目数（含可能新增的 Exif/GPS 指针）
    const ifd0Count = ifd0NoPtr.length + 1 /*GPS指针*/ + (hasExif ? 1 : 0);
    let cursor = 8; // TIFF 头
    const ifd0Offset = cursor;
    cursor += ifdSize(ifd0Count);
    const ifd0DataOffset = cursor;
    cursor += extSize(ifd0NoPtr);
    let exifIfdOffset = 0, exifDataOffset = 0;
    if (hasExif) {
      exifIfdOffset = cursor;
      cursor += ifdSize(exifNoPtr.length + (hasInterop ? 1 : 0));
      exifDataOffset = cursor;
      cursor += extSize(exifNoPtr);
    }
    let interopOffset = 0, interopDataOffset = 0;
    if (hasInterop) {
      interopOffset = cursor;
      cursor += ifdSize(interopEntries.length);
      interopDataOffset = cursor;
      cursor += extSize(interopEntries);
    }
    const gpsIfdOffset = cursor;
    cursor += ifdSize(gpsEntries.length);
    const gpsDataOffset = cursor;
    cursor += extSize(gpsEntries);
    let ifd1Offset = 0, ifd1DataOffset = 0, thumbOffset = 0;
    if (hasIfd1) {
      ifd1Offset = cursor;
      cursor += ifdSize(ifd1Entries.length);
      ifd1DataOffset = cursor;
      cursor += extSize(ifd1Entries);
      // 缩略图数据：找 IFD1 里的 JPEGInterchangeFormat(0x0201) 与 Length(0x0202)
      // 直接从原 TIFF 尾部拷贝原始缩略图
    }
    const totalSize = cursor + (parsed.thumbBytes ? parsed.thumbBytes.length : 0);
    const out = new Uint8Array(totalSize);
    // TIFF 头
    out[0] = little ? 0x49 : 0x4D;
    out[1] = little ? 0x49 : 0x4D;
    out.set(u16(42, little), 2);
    out.set(u32(ifd0Offset, little), 4);
    // 通用 IFD 写入器
    function writeIFD(entries, offset, dataOffset, nextIfdOffset, extraPtrs) {
      const all = entries.slice();
      if (extraPtrs) for (const p of extraPtrs) all.push(p);
      all.sort((a, b) => a.tag - b.tag);
      out.set(u16(all.length, little), offset);
      let dataCursor = dataOffset;
      for (let i = 0; i < all.length; i++) {
        const e = all[i];
        const pos = offset + 2 + i * 12;
        out.set(u16(e.tag, little), pos);
        out.set(u16(e.type, little), pos + 2);
        out.set(u32(e.count, little), pos + 4);
        const sz = e.data.length;
        if (sz <= 4) {
          for (let k = 0; k < 4; k++) out[pos + 8 + k] = k < sz ? e.data[k] : 0;
        } else {
          out.set(u32(dataCursor, little), pos + 8);
          out.set(e.data, dataCursor);
          dataCursor += sz + (sz % 2);
        }
      }
      out.set(u32(nextIfdOffset || 0, little), offset + 2 + all.length * 12);
    }
    function ptrEntry(tag, value) {
      return { tag, type: 4, count: 1, data: new Uint8Array(u32(value, little)) };
    }
    // IFD0
    const ifd0Extra = [ptrEntry(0x8825, gpsIfdOffset)];
    if (hasExif) ifd0Extra.push(ptrEntry(0x8769, exifIfdOffset));
    writeIFD(ifd0NoPtr, ifd0Offset, ifd0DataOffset, hasIfd1 ? ifd1Offset : 0, ifd0Extra);
    // ExifIFD
    if (hasExif) {
      const exifExtra = hasInterop ? [ptrEntry(0xA005, interopOffset)] : [];
      writeIFD(exifNoPtr, exifIfdOffset, exifDataOffset, 0, exifExtra);
    }
    // Interop
    if (hasInterop) {
      writeIFD(interopEntries, interopOffset, interopDataOffset, 0, []);
    }
    // GPS
    writeIFD(gpsEntries, gpsIfdOffset, gpsDataOffset, 0, []);
    // IFD1（缩略图）
    if (hasIfd1) {
      // 修正缩略图偏移指向新位置
      const thumbStart = cursor;
      const fixed = ifd1Entries.map(e => {
        if (e.tag === 0x0201 && e.data.length >= 4) {
          return { tag: e.tag, type: e.type, count: e.count,
                   data: new Uint8Array(u32(thumbStart, little)) };
        }
        return e;
      });
      writeIFD(fixed, ifd1Offset, ifd1DataOffset, 0, []);
      if (parsed.thumbBytes) out.set(parsed.thumbBytes, thumbStart);
    }
    return out;
  }
  /* ================= 生成 GPS 条目 ================= */
  function makeGpsEntries(lat, lng, altitude, dateTime) {
    const latRef = lat >= 0 ? 'N' : 'S';
    const lngRef = lng >= 0 ? 'E' : 'W';
    const entries = [
      { tag: 0x0000, type: 1, count: 4, data: new Uint8Array([2, 3, 0, 0]) },
      { tag: 0x0001, type: 2, count: 2, data: new Uint8Array(asciiBytes(latRef)) },
      { tag: 0x0002, type: 5, count: 3, data: new Uint8Array(ratBytes(degToDmsRational(lat), false)) },
      { tag: 0x0003, type: 2, count: 2, data: new Uint8Array(asciiBytes(lngRef)) },
      { tag: 0x0004, type: 5, count: 3, data: new Uint8Array(ratBytes(degToDmsRational(lng), false)) },
    ];
    if (altitude !== null && altitude !== undefined && isFinite(altitude)) {
      entries.push({ tag: 0x0005, type: 1, count: 1, data: new Uint8Array([altitude < 0 ? 1 : 0]) });
      entries.push({ tag: 0x0006, type: 5, count: 1,
                     data: new Uint8Array(ratBytes([[Math.round(Math.abs(altitude) * 100), 100]], false)) });
    }
    const now = dateTime instanceof Date ? dateTime : new Date();
    entries.push({ tag: 0x0007, type: 5, count: 3,
                   data: new Uint8Array(ratBytes([[now.getUTCHours(), 1], [now.getUTCMinutes(), 1], [now.getUTCSeconds(), 1]], false)) });
    entries.push({ tag: 0x001D, type: 2, count: 11,
                   data: new Uint8Array(asciiBytes(now.getUTCFullYear() + ':' + pad2(now.getUTCMonth() + 1) + ':' + pad2(now.getUTCDate()))) });
    return entries;
  }
  /* ================= 主入口：精准打补丁 ================= */
  /**
   * 只修改 GPS，其余全部保留。
   * @param {Uint8Array} jpegBytes 原图
   * @param {Object} gps {lat, lng, altitude, dateTime}
   * @returns {{bytes:Uint8Array, mode:string}}
   */
  function patchGps(jpegBytes, gps) {
    const b = jpegBytes;
    if (b.length < 4 || b[0] !== 0xFF || b[1] !== 0xD8) throw new Error('不是有效的 JPEG 文件');
    // 扫描所有段，定位 APP1/Exif
    let pos = 2;
    let exifSegStart = -1, exifSegEnd = -1, tiffStart = -1;
    while (pos < b.length - 1) {
      if (b[pos] !== 0xFF) break;
      const marker = b[pos + 1];
      if (marker === 0xDA || marker === 0xD9) break;
      if (marker === 0xD8 || marker === 0x01 || (marker >= 0xD0 && marker <= 0xD7)) { pos += 2; continue; }
      const segLen = (b[pos + 2] << 8) | b[pos + 3];
      if (segLen < 2) break;
      const segEnd = pos + 2 + segLen;
      if (marker === 0xE1 && b[pos + 4] === 0x45 && b[pos + 5] === 0x78 &&
          b[pos + 6] === 0x69 && b[pos + 7] === 0x66) {
        exifSegStart = pos;
        exifSegEnd = segEnd;
        tiffStart = pos + 10;
        break;
      }
      pos = segEnd;
    }
    const gpsEntries = makeGpsEntries(gps.lat, gps.lng, gps.altitude, gps.dateTime);
    if (exifSegStart < 0) {
      // 原图无 EXIF：走新建路径（此时不存在"丢失原信息"问题）
      return { bytes: null, mode: 'no-exif' };
    }
    const tiff = b.subarray(tiffStart, exifSegEnd);
    const parsed = parseTiff(tiff);
    // 提取缩略图原始字节
    let thumbBytes = null;
    if (parsed.ifd1) {
      let thumbOff = null, thumbLen = null;
      for (const e of parsed.ifd1.entries) {
        if (e.tag === 0x0201 && e.data.length >= 4) {
          thumbOff = parsed.little
            ? (e.data[0] | (e.data[1] << 8) | (e.data[2] << 16) | (e.data[3] << 24)) >>> 0
            : ((e.data[0] << 24) | (e.data[1] << 16) | (e.data[2] << 8) | e.data[3]) >>> 0;
        }
        if (e.tag === 0x0202 && e.data.length >= 4) {
          thumbLen = parsed.little
            ? (e.data[0] | (e.data[1] << 8) | (e.data[2] << 16) | (e.data[3] << 24)) >>> 0
            : ((e.data[0] << 24) | (e.data[1] << 16) | (e.data[2] << 8) | e.data[3]) >>> 0;
        }
      }
      if (thumbOff !== null && thumbLen !== null && thumbOff + thumbLen <= tiff.length) {
        thumbBytes = tiff.slice(thumbOff, thumbOff + thumbLen);
      }
    }
    parsed.thumbBytes = thumbBytes;
    // GPS 条目需按原图字节序生成
    const gpsEntriesLE = makeGpsEntriesLE(gps.lat, gps.lng, gps.altitude, gps.dateTime, parsed.little);
    const newTiff = buildTiff(parsed, gpsEntriesLE);
    // 组装新 APP1
    const exifId = [0x45, 0x78, 0x69, 0x66, 0x00, 0x00];
    const payloadLen = exifId.length + newTiff.length;
    const segLen = payloadLen + 2;
    if (segLen > 0xFFFF) throw new Error('EXIF 数据过大');
    const newSeg = new Uint8Array(2 + segLen);
    newSeg[0] = 0xFF; newSeg[1] = 0xE1;
    newSeg[2] = (segLen >> 8) & 0xff;
    newSeg[3] = segLen & 0xff;
    newSeg.set(exifId, 4);
    newSeg.set(newTiff, 10);
    // 拼接：原图 EXIF 段之前 + 新 EXIF + 原图 EXIF 段之后
    const out = new Uint8Array(b.length - (exifSegEnd - exifSegStart) + newSeg.length);
    out.set(b.subarray(0, exifSegStart), 0);
    out.set(newSeg, exifSegStart);
    out.set(b.subarray(exifSegEnd), exifSegStart + newSeg.length);
    return { bytes: out, mode: 'patched' };
  }
  // 按指定字节序生成 GPS 条目
  function makeGpsEntriesLE(lat, lng, altitude, dateTime, little) {
    const latRef = lat >= 0 ? 'N' : 'S';
    const lngRef = lng >= 0 ? 'E' : 'W';
    const entries = [
      { tag: 0x0000, type: 1, count: 4, data: new Uint8Array([2, 3, 0, 0]) },
      { tag: 0x0001, type: 2, count: 2, data: new Uint8Array(asciiBytes(latRef)) },
      { tag: 0x0002, type: 5, count: 3, data: new Uint8Array(ratBytes(degToDmsRational(lat), little)) },
      { tag: 0x0003, type: 2, count: 2, data: new Uint8Array(asciiBytes(lngRef)) },
      { tag: 0x0004, type: 5, count: 3, data: new Uint8Array(ratBytes(degToDmsRational(lng), little)) },
    ];
    if (altitude !== null && altitude !== undefined && isFinite(altitude)) {
      entries.push({ tag: 0x0005, type: 1, count: 1, data: new Uint8Array([altitude < 0 ? 1 : 0]) });
      entries.push({ tag: 0x0006, type: 5, count: 1,
                     data: new Uint8Array(ratBytes([[Math.round(Math.abs(altitude) * 100), 100]], little)) });
    }
    const now = dateTime instanceof Date ? dateTime : new Date();
    entries.push({ tag: 0x0007, type: 5, count: 3,
                   data: new Uint8Array(ratBytes([[now.getUTCHours(), 1], [now.getUTCMinutes(), 1], [now.getUTCSeconds(), 1]], little)) });
    entries.push({ tag: 0x001D, type: 2, count: 11,
                   data: new Uint8Array(asciiBytes(now.getUTCFullYear() + ':' + pad2(now.getUTCMonth() + 1) + ':' + pad2(now.getUTCDate()))) });
    return entries;
  }
  global.ExifPatch = { patchGps, parseTiff, buildTiff, makeGpsEntriesLE };
})(typeof window !== 'undefined' ? window : globalThis);