/**
 * exif-gps.js —— 纯前端 JPEG EXIF GPS 写入引擎（无第三方依赖）
 *
 * 写入标签（手机相册 / Google Photos / 地图 App 均可识别）：
 *   IFD0 : Make, Model, Orientation, Software, DateTime, ExifIFD指针, GPS IFD指针
 *   ExifIFD : DateTimeOriginal, DateTimeDigitized
 *   GPS  : GPSVersionID, GPSLatitudeRef, GPSLatitude,
 *          GPSLongitudeRef, GPSLongitude,
 *          GPSAltitudeRef, GPSAltitude, GPSTimeStamp, GPSDateStamp
 *
 * 规则：值长度 <= 4 字节内联进条目，> 4 字节写入数据区（偏移）。
 */
(function (global) {
  'use strict';
  const TYPE_SIZE = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8 };
  function u16be(v) { return [(v >> 8) & 0xff, v & 0xff]; }
  function u32be(v) { return [(v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff]; }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function asciiBytes(str) {
    const out = [];
    for (let i = 0; i < str.length; i++) {
      const c = str.charCodeAt(i);
      out.push(c >= 32 && c < 127 ? c : 63); // EXIF ASCII 段仅允许可打印 ASCII
    }
    out.push(0);
    return out;
  }
  // 十进制度 -> [[度,1],[分,1],[秒*10000,10000]]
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
  function formatExifDateTime(d) {
    return d.getFullYear() + ':' + pad2(d.getMonth() + 1) + ':' + pad2(d.getDate()) +
      ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }
  function ratBytes(pairs) {
    const out = [];
    for (const [n, d] of pairs) { out.push(...u32be(n >>> 0), ...u32be(d >>> 0)); }
    return new Uint8Array(out);
  }
  /**
   * 构建 IFD 字节（含外部数据区）。
   * @param {Array} entries [{tag,type,count,data:Uint8Array}]
   * @param {Number} ifdOffset   本 IFD 相对 TIFF 块起点偏移
   * @param {Number} dataOffset  外部数据区相对 TIFF 块起点偏移
   */
  function buildIFD(entries, ifdOffset, dataOffset) {
    entries.sort((a, b) => a.tag - b.tag);
    const ifdBytes = [];
    const dataBytes = [];
    let cursor = dataOffset;
    ifdBytes.push(...u16be(entries.length));
    for (const e of entries) {
      const size = e.data.length;
      ifdBytes.push(...u16be(e.tag), ...u16be(e.type), ...u32be(e.count));
      if (size <= 4) {
        const inline = new Array(4).fill(0);
        for (let i = 0; i < size; i++) inline[i] = e.data[i];
        ifdBytes.push(...inline);
      } else {
        ifdBytes.push(...u32be(cursor));
        for (let i = 0; i < size; i++) dataBytes.push(e.data[i]);
        if (size % 2 === 1) dataBytes.push(0);
        cursor += size + (size % 2);
      }
    }
    ifdBytes.push(...u32be(0)); // 无下一个 IFD
    return { ifdBytes, dataBytes, endOffset: cursor };
  }
  // 计算某组条目的外部数据区总大小
  function externalDataSize(entries) {
    let n = 0;
    for (const e of entries) {
      const sz = e.data.length;
      if (sz > 4) n += sz + (sz % 2);
    }
    return n;
  }
  /**
   * 生成完整 APP1 段（FFE1 + 长度 + "Exif\0\0" + TIFF）。
   * @param {Object} opts {lat,lng,altitude,make,model,software,dateTime,orientation}
   * @returns {Uint8Array}
   */
  function buildExifSegment(opts) {
    const lat = Number(opts.lat);
    const lng = Number(opts.lng);
    if (!isFinite(lat) || !isFinite(lng)) throw new Error('经纬度无效');
    if (lat < -90 || lat > 90) throw new Error('纬度必须在 -90 ~ 90 之间');
    if (lng < -180 || lng > 180) throw new Error('经度必须在 -180 ~ 180 之间');
    const now = opts.dateTime instanceof Date ? opts.dateTime : new Date();
    // writeTime=false 表示「不写任何时间字段」（原图无拍摄时间时，只加坐标不动时间）
    const writeTime = opts.writeTime !== false;
    // 优先使用原图拍摄时间（字符串原样保留），否则用传入时间
    const dateStr = (typeof opts.originalDateTime === 'string' && opts.originalDateTime)
      ? opts.originalDateTime
      : (writeTime ? formatExifDateTime(now) : null);
    /* ---------- 组装三组条目 ---------- */
    const ifd0Entries = [];
    if (opts.make) ifd0Entries.push({ tag: 0x010F, type: 2, count: 0, data: new Uint8Array(asciiBytes(opts.make)) });
    if (opts.model) ifd0Entries.push({ tag: 0x0110, type: 2, count: 0, data: new Uint8Array(asciiBytes(opts.model)) });
    ifd0Entries.push({ tag: 0x0112, type: 3, count: 1, data: new Uint8Array(u16be(opts.orientation || 1)) });
    // 不自动写 Software（程序名称），保持原图干净
    if (opts.software) {
      ifd0Entries.push({ tag: 0x0131, type: 2, count: 0, data: new Uint8Array(asciiBytes(opts.software)) });
    }
    if (writeTime && dateStr) {
      ifd0Entries.push({ tag: 0x0132, type: 2, count: 0, data: new Uint8Array(asciiBytes(dateStr)) });
    }
    ifd0Entries.push({ tag: 0x8769, type: 4, count: 1, data: new Uint8Array(4) }); // ExifIFD 指针，稍后填
    ifd0Entries.push({ tag: 0x8825, type: 4, count: 1, data: new Uint8Array(4) }); // GPS IFD 指针，稍后填
    const exifEntries = [];
    if (writeTime && dateStr) {
      exifEntries.push({ tag: 0x9003, type: 2, count: 0, data: new Uint8Array(asciiBytes(dateStr)) });
      exifEntries.push({ tag: 0x9004, type: 2, count: 0, data: new Uint8Array(asciiBytes(dateStr)) });
    }
    const latRef = lat >= 0 ? 'N' : 'S';
    const lngRef = lng >= 0 ? 'E' : 'W';
    const gpsEntries = [
      { tag: 0x0000, type: 1, count: 4, data: new Uint8Array([2, 3, 0, 0]) },
      { tag: 0x0001, type: 2, count: 2, data: new Uint8Array(asciiBytes(latRef)) },
      { tag: 0x0002, type: 5, count: 3, data: ratBytes(degToDmsRational(lat)) },
      { tag: 0x0003, type: 2, count: 2, data: new Uint8Array(asciiBytes(lngRef)) },
      { tag: 0x0004, type: 5, count: 3, data: ratBytes(degToDmsRational(lng)) },
    ];
    const alt = Number(opts.altitude);
    if (opts.altitude !== null && opts.altitude !== undefined && opts.altitude !== '' && isFinite(alt)) {
      gpsEntries.push({ tag: 0x0005, type: 1, count: 1, data: new Uint8Array([alt < 0 ? 1 : 0]) });
      gpsEntries.push({ tag: 0x0006, type: 5, count: 1, data: ratBytes([[Math.round(Math.abs(alt) * 100), 100]]) });
    }
    if (writeTime) {
      gpsEntries.push({
        tag: 0x0007, type: 5, count: 3,
        data: ratBytes([[now.getUTCHours(), 1], [now.getUTCMinutes(), 1], [now.getUTCSeconds(), 1]])
      });
      gpsEntries.push({
        tag: 0x001D, type: 2, count: 11,
        data: new Uint8Array(asciiBytes(now.getUTCFullYear() + ':' + pad2(now.getUTCMonth() + 1) + ':' + pad2(now.getUTCDate())))
      });
    }
    // 统一修正 count（ASCII 类按实际字节数）
    for (const list of [ifd0Entries, exifEntries, gpsEntries]) {
      for (const e of list) {
        if (e.type === 2) e.count = e.data.length;
      }
    }
    /* ---------- 布局计算 ---------- */
    const TIFF_HEADER = 8;
    const ifd0Offset = TIFF_HEADER;
    const ifd0Size = 2 + ifd0Entries.length * 12 + 4;
    const ifd0DataOffset = ifd0Offset + ifd0Size;
    const ifd0DataSize = externalDataSize(ifd0Entries);
    const exifIfdOffset = ifd0DataOffset + ifd0DataSize;
    const exifIfdSize = 2 + exifEntries.length * 12 + 4;
    const exifDataOffset = exifIfdOffset + exifIfdSize;
    const exifDataSize = externalDataSize(exifEntries);
    const gpsIfdOffset = exifDataOffset + exifDataSize;
    const gpsIfdSize = 2 + gpsEntries.length * 12 + 4;
    const gpsDataOffset = gpsIfdOffset + gpsIfdSize;
    const gpsDataSize = externalDataSize(gpsEntries);
    const tiffSize = gpsDataOffset + gpsDataSize;
    /* ---------- 回填指针 ---------- */
    for (const e of ifd0Entries) {
      if (e.tag === 0x8769) e.data = new Uint8Array(u32be(exifIfdOffset));
      if (e.tag === 0x8825) e.data = new Uint8Array(u32be(gpsIfdOffset));
    }
    /* ---------- 写入 TIFF 块 ---------- */
    const tiff = new Uint8Array(tiffSize);
    tiff[0] = 0x4D; tiff[1] = 0x4D;            // "MM" 大端
    tiff.set(u16be(42), 2);
    tiff.set(u32be(ifd0Offset), 4);
    const a = buildIFD(ifd0Entries, ifd0Offset, ifd0DataOffset);
    tiff.set(a.ifdBytes, ifd0Offset);
    tiff.set(a.dataBytes, ifd0DataOffset);
    const b = buildIFD(exifEntries, exifIfdOffset, exifDataOffset);
    tiff.set(b.ifdBytes, exifIfdOffset);
    tiff.set(b.dataBytes, exifDataOffset);
    const c = buildIFD(gpsEntries, gpsIfdOffset, gpsDataOffset);
    tiff.set(c.ifdBytes, gpsIfdOffset);
    tiff.set(c.dataBytes, gpsDataOffset);
    /* ---------- 包装 APP1 ---------- */
    const exifId = [0x45, 0x78, 0x69, 0x66, 0x00, 0x00];
    const payloadLen = exifId.length + tiff.length;
    const segLen = payloadLen + 2;
    if (segLen > 0xFFFF) throw new Error('EXIF 数据过大');
    const out = new Uint8Array(2 + segLen);
    out[0] = 0xFF; out[1] = 0xE1;
    out[2] = (segLen >> 8) & 0xff;
    out[3] = segLen & 0xff;
    out.set(exifId, 4);
    out.set(tiff, 4 + exifId.length);
    return out;
  }
  /**
   * 把 EXIF 段注入 JPEG。
   * 关键：先移除文件头中「所有」旧的 APP1/EXIF 段，再插入唯一的新 EXIF，
   * 避免新旧 EXIF 并存导致 Windows 读到旧段（无 GPS）而看不到位置。
   */
  function injectExif(jpegBytes, exifSegment) {
    const b = jpegBytes;
    if (b.length < 4 || b[0] !== 0xFF || b[1] !== 0xD8) throw new Error('不是有效的 JPEG 文件');
    const parts = [b.subarray(0, 2)];   // SOI
    let pos = 2;
    let inserted = false;
    let removedCount = 0;
    // 插入点：跳过 SOI 后紧跟的 APP0(JFIF)，保持 JFIF 在最前（兼容性最好）
    let sawApp0 = false;
    while (pos < b.length - 1) {
      if (b[pos] !== 0xFF) break;
      const marker = b[pos + 1];
      // 无长度字段的标记
      if (marker === 0xD8 || marker === 0x01 || (marker >= 0xD0 && marker <= 0xD7)) {
        parts.push(b.subarray(pos, pos + 2)); pos += 2; continue;
      }
      // 图像数据开始 / 结束：此后不再处理
      if (marker === 0xDA || marker === 0xD9) {
        if (!inserted) { parts.push(exifSegment); inserted = true; }
        parts.push(b.subarray(pos)); pos = b.length; break;
      }
      const segLen = (b[pos + 2] << 8) | b[pos + 3];
      const segEnd = pos + 2 + segLen;
      if (segEnd > b.length || segLen < 2) {
        if (!inserted) { parts.push(exifSegment); inserted = true; }
        parts.push(b.subarray(pos)); pos = b.length; break;
      }
      // 判断是否为 EXIF 段
      const isExif = marker === 0xE1 && segLen >= 8 &&
        b[pos + 4] === 0x45 && b[pos + 5] === 0x78 &&
        b[pos + 6] === 0x69 && b[pos + 7] === 0x66;
      if (isExif) {
        // 丢弃所有旧 EXIF 段
        removedCount++;
        pos = segEnd;
        continue;
      }
      // APP0(JFIF) 保留在最前
      if (marker === 0xE0 && !sawApp0 && !inserted) {
        parts.push(b.subarray(pos, segEnd));
        sawApp0 = true;
        pos = segEnd;
        // APP0 之后立刻插入新 EXIF（保证排在所有 APP1 之前）
        parts.push(exifSegment);
        inserted = true;
        continue;
      }
      // 关键：遇到任何 APP1 段（含 XMP、IPTC 等），若 EXIF 还没插入，
      // 必须先插入我们的 EXIF，确保 Windows 读到的第一个 APP1 带 GPS
      if (!inserted && marker === 0xE1) {
        parts.push(exifSegment);
        inserted = true;
      }
      // 其他段：若尚未插入 EXIF，在第一个非 APPn 段之前插入
      if (!inserted && !(marker >= 0xE0 && marker <= 0xEF)) {
        parts.push(exifSegment);
        inserted = true;
      }
      parts.push(b.subarray(pos, segEnd));
      pos = segEnd;
    }
    if (!inserted) parts.push(exifSegment);
    // 合并
    let total = 0;
    for (const p of parts) total += p.length;
    const out = new Uint8Array(total);
    let off = 0;
    for (const p of parts) { out.set(p, off); off += p.length; }
    // 调试信息（可选）
    if (typeof console !== 'undefined' && console.debug) {
      console.debug('[ExifGPS] 移除旧 EXIF 段:', removedCount, '个');
    }
    return out;
  }
  /**
   * 读取原图 EXIF 中的拍摄时间与相机信息（用于原样保留）。
   * @param {Uint8Array} jpegBytes
   * @returns {{dateTime:string|null, make:string|null, model:string|null, orientation:number|null}}
   */
  function readExifMeta(jpegBytes) {
    const empty = { dateTime: null, make: null, model: null, orientation: null };
    const b = jpegBytes;
    if (!b || b.length < 4 || b[0] !== 0xFF || b[1] !== 0xD8) return empty;
    let pos = 2, tiffStart = -1;
    while (pos < b.length - 1) {
      if (b[pos] !== 0xFF) break;
      const marker = b[pos + 1];
      if (marker === 0xDA || marker === 0xD9) break;
      if (marker === 0xD8 || marker === 0x01 || (marker >= 0xD0 && marker <= 0xD7)) { pos += 2; continue; }
      const segLen = (b[pos + 2] << 8) | b[pos + 3];
      if (segLen < 2) break;
      if (marker === 0xE1 && b[pos + 4] === 0x45 && b[pos + 5] === 0x78 &&
          b[pos + 6] === 0x69 && b[pos + 7] === 0x66) {
        tiffStart = pos + 10;
        break;
      }
      pos += 2 + segLen;
    }
    if (tiffStart < 0) return empty;
    try {
      const dv = new DataView(b.buffer, b.byteOffset + tiffStart);
      const little = dv.getUint16(0) === 0x4949;
      const r16 = (o) => dv.getUint16(o, little);
      const r32 = (o) => dv.getUint32(o, little);
      if (r16(2) !== 42) return empty;
      const ifd0 = r32(4);
      function findTag(ifdOff, tag) {
        const n = r16(ifdOff);
        for (let i = 0; i < n; i++) {
          const e = ifdOff + 2 + i * 12;
          if (r16(e) === tag) return { type: r16(e + 2), count: r32(e + 4), entry: e };
        }
        return null;
      }
      function valueOffset(ent) {
        const size = TYPE_SIZE[ent.type] * ent.count;
        return size <= 4 ? ent.entry + 8 : r32(ent.entry + 8);
      }
      function readAscii(ent) {
        if (!ent) return null;
        const off = valueOffset(ent);
        let str = '';
        for (let i = 0; i < ent.count; i++) {
          const c = b[tiffStart + off + i];
          if (c === 0) break;
          str += String.fromCharCode(c);
        }
        return str || null;
      }
      const out = { dateTime: null, make: null, model: null, orientation: null };
      // IFD0 基础信息
      const makeE = findTag(ifd0, 0x010F);
      const modelE = findTag(ifd0, 0x0110);
      const orientE = findTag(ifd0, 0x0112);
      const dtE = findTag(ifd0, 0x0132);
      out.make = readAscii(makeE);
      out.model = readAscii(modelE);
      if (orientE) out.orientation = r16(valueOffset(orientE));
      if (dtE) out.dateTime = readAscii(dtE);
      // ExifIFD 里的 DateTimeOriginal 优先级最高
      const exifPtr = findTag(ifd0, 0x8769);
      if (exifPtr) {
        const exifIfd = r32(exifPtr.entry + 8);
        const dtoE = findTag(exifIfd, 0x9003);   // DateTimeOriginal
        const dtdE = findTag(exifIfd, 0x9004);   // DateTimeDigitized
        const dto = readAscii(dtoE);
        if (dto) out.dateTime = dto;
        else {
          const dtd = readAscii(dtdE);
          if (dtd) out.dateTime = dtd;
        }
      }
      return out;
    } catch (e) {
      return empty;
    }
  }
  /**
   * 读取 JPEG 中已有的 EXIF GPS（用于回显）。
   * @returns {{lat:number,lng:number}|null}
   */
  function readExifGps(jpegBytes) {
    const b = jpegBytes;
    if (b.length < 4 || b[0] !== 0xFF || b[1] !== 0xD8) return null;
    let pos = 2, tiffStart = -1;
    while (pos < b.length - 1) {
      if (b[pos] !== 0xFF) break;
      const marker = b[pos + 1];
      if (marker === 0xDA || marker === 0xD9) break;
      if (marker === 0xD8 || marker === 0x01 || (marker >= 0xD0 && marker <= 0xD7)) { pos += 2; continue; }
      const segLen = (b[pos + 2] << 8) | b[pos + 3];
      if (marker === 0xE1 && b[pos + 4] === 0x45 && b[pos + 5] === 0x78 && b[pos + 6] === 0x69 && b[pos + 7] === 0x66) {
        tiffStart = pos + 10; break;
      }
      pos += 2 + segLen;
    }
    if (tiffStart < 0) return null;
    const dv = new DataView(b.buffer, b.byteOffset + tiffStart);
    const little = dv.getUint16(0) === 0x4949;
    const r16 = (o) => dv.getUint16(o, little);
    const r32 = (o) => dv.getUint32(o, little);
    if (r16(2) !== 42) return null;
    const ifd0 = r32(4);
    function findTag(ifdOff, tag) {
      const n = r16(ifdOff);
      for (let i = 0; i < n; i++) {
        const e = ifdOff + 2 + i * 12;
        if (r16(e) === tag) return { type: r16(e + 2), count: r32(e + 4), entry: e };
      }
      return null;
    }
    function valueOffset(ent) {
      const size = TYPE_SIZE[ent.type] * ent.count;
      return size <= 4 ? ent.entry + 8 : r32(ent.entry + 8);
    }
    const gpsPtr = findTag(ifd0, 0x8825);
    if (!gpsPtr) return null;
    const gpsIfd = r32(gpsPtr.entry + 8);
    const latE = findTag(gpsIfd, 0x0002);
    const lngE = findTag(gpsIfd, 0x0004);
    if (!latE || !lngE) return null;
    function readRat(ent) {
      const off = valueOffset(ent);
      const arr = [];
      for (let i = 0; i < 3; i++) {
        const num = r32(off + i * 8), den = r32(off + i * 8 + 4);
        arr.push(den === 0 ? 0 : num / den);
      }
      return arr;
    }
    const latDms = readRat(latE), lngDms = readRat(lngE);
    let lat = latDms[0] + latDms[1] / 60 + latDms[2] / 3600;
    let lng = lngDms[0] + lngDms[1] / 60 + lngDms[2] / 3600;
    const latRefE = findTag(gpsIfd, 0x0001);
    const lngRefE = findTag(gpsIfd, 0x0003);
    if (latRefE && String.fromCharCode(b[tiffStart + valueOffset(latRefE)]) === 'S') lat = -lat;
    if (lngRefE && String.fromCharCode(b[tiffStart + valueOffset(lngRefE)]) === 'W') lng = -lng;
    return { lat, lng };
  }
  global.ExifGPS = { buildExifSegment, injectExif, readExifGps, readExifMeta, degToDmsRational, formatExifDateTime };
})(typeof window !== 'undefined' ? window : globalThis);