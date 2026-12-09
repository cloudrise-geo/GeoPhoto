# GeoPhoto · 照片坐标写入工具

> 把经纬度写进照片，传到手机后相册里点开就能看到地图位置。

一个**纯本地运行**的轻量工具：选一张 JPG，填入经纬度，即可把 GPS 信息写入照片的 EXIF。
写入后照片在手机相册、地图 App 里都能正确显示位置，同时**拍摄时间、相机型号、光圈快门、缩略图等所有原有信息一字不动**。

---

## ✨ 特性

- **只改位置，其余全保留** —— 拍摄时间、相机型号、光圈、快门、ISO、镜头、白平衡、缩略图、XMP 元数据全部原样保留，图像像素零改动（无损）
- **三套坐标系自动换算** —— WGS-84 / GCJ-02（高德·腾讯）/ BD-09（百度）互转，精度 < 5 厘米
- **完全本地处理** —— 照片不上传任何服务器，隐私安全
- **多种使用方式** —— 网页版（在线 / 离线 / 服务器部署）、分离版源码、桌面版 exe
- **文件时间可控** —— 桌面版保存后自动保持原文件的创建 / 修改 / 访问时间不变

---

## 🚀 立即开始

| 版本 | 使用方式 | 说明 |
|---|---|---|
| 🌐 **网页版** | [**在线使用 →**](https://geophoto.147753.xyz/geophoto.html) | 点开即用，无需下载安装，带地图选点 |
| 🌐 网页版（离线） | [web/GeoPhoto.html](web/GeoPhoto.html) | 255 KB，存到本地双击打开，断网也能用 |
| 💻 **桌面版** | [**下载 exe →**](https://github.com/cloudrise-geo/GeoPhoto/releases/download/v1.0.0/GeoPhotoDesktop.exe) | Windows 28.4 MB，文件时间保持不变 |

> 网页版推荐**在线使用**，打开就能操作；需要离线或部署到内网时，再下载单文件版。
> 所有版本见 [Releases](https://github.com/cloudrise-geo/GeoPhoto/releases)。
---
## 🚀 四种使用方式

### 方式一：网页版 · 在线使用（最简单，推荐新手）

直接打开 [在线版](https://geophoto.147753.xyz/geophoto.html) 即可使用；
也可以下载 [web/GeoPhoto.html](web/GeoPhoto.html) 到本地，双击离线使用。

- ✅ 无需安装、无需联网（地图底图需联网）
- ✅ 带地图选点，可直接在地图上点击取坐标
- ✅ 单文件，方便拷贝分享

### 方式二：网页版 · 部署到服务器（团队 / 多人在线用）

`web/` 目录是纯静态站点，可直接部署到任意静态服务器：

```bash
# 方式 A：Python 自带服务器（临时测试）
cd web
python -m http.server 8000
# 浏览器访问 http://localhost:8000/GeoPhoto.html

# 方式 B：Nginx / Apache / GitHub Pages / Vercel / Netlify
# 把 web/ 目录整体上传即可，入口文件为 GeoPhoto.html
```

> 💡 部署到公网时建议启用 HTTPS，浏览器定位功能（「我的位置」按钮）需要安全上下文。

### 方式三：网页版 · 分离版源码（二次开发用）

`web/source/` 是未打包的源码结构，便于阅读和修改：

```
web/source/
├── index.html       # 页面结构与主逻辑
├── exif-gps.js      # EXIF 构建 / 注入
├── exif-patch.js    # 精准补丁引擎（只替换 GPS 子 IFD）
├── leaflet.js       # 地图库（本地副本）
└── leaflet.css
```

- 本机运行：双击 `index.html`，或起本地服务 `python -m http.server`
- 部署服务器：整个目录上传即可
- 修改后可用根目录的 `sync_build.py` 重新打包成单文件版

### 方式四：桌面版（Windows，功能最全）

下载 `desktop/GeoPhotoDesktop.exe`，双击运行，无需安装。

- ✅ 保存后**自动保持原文件创建 / 修改 / 访问时间不变**
- ✅ 支持直接覆盖原文件
- ✅ 无需浏览器，无网络依赖
- ⚠️ 仅支持 Windows；无地图选点（粘贴坐标）

---

## 📦 目录结构

```
GeoPhoto/
├── README.md                    本文件
├── web/
│   ├── GeoPhoto.html            单文件版（双击即用）
│   ├── README.md                网页版详细操作指引
│   └── source/                  分离版源码，便于二次开发
│       ├── index.html
│       ├── exif-gps.js
│       ├── exif-patch.js
│       ├── leaflet.js
│       └── leaflet.css
├── desktop/
│   ├── GeoPhotoDesktop.exe      Windows 可执行程序
│   ├── README.md                桌面版详细操作指引
│   ├── GeoPhotoDesktop.py       源码
│   ├── exif_core.py             EXIF 精准补丁引擎
│   ├── coord_conv.py            坐标系转换
│   └── piexif/                  内嵌依赖
└── test-images/
    ├── 1-gps-time.jpg           有坐标 + 有拍摄时间
    ├── 2-gps-notime.jpg         有坐标 + 无拍摄时间
    ├── 3-nogps-time.jpg         无坐标 + 有拍摄时间
    ├── 4-nogps-notime.jpg       无坐标 + 无拍摄时间
    └── README.md                四种组合的验证说明
```

---

## 🧪 测试图片

`test-images/` 目录提供 4 张覆盖所有 EXIF 组合的测试图，用于验证工具行为是否符合预期：

| 文件 | 原图有坐标 | 原图有拍摄时间 | 预期结果 |
|---|---|---|---|
| `1-gps-time.jpg` | ✅ | ✅ | 坐标被覆盖，拍摄时间**保持不变** |
| `2-gps-notime.jpg` | ✅ | ❌ | 坐标被覆盖，拍摄时间**仍然为空** |
| `3-nogps-time.jpg` | ❌ | ✅ | 新增坐标，拍摄时间**保持不变** |
| `4-nogps-notime.jpg` | ❌ | ❌ | 新增坐标，拍摄时间**仍然为空** |

详细说明见 [test-images/README.md](test-images/README.md)。

> 这 4 张图是专门生成的测试素材，可随意修改、覆盖，不会影响项目。

---

## 🎯 核心原理

工具不重新编码图像，而是**直接操作 JPEG 的 EXIF 段**：

1. 解析 JPEG 中的 APP1/EXIF 段，完整读取 TIFF 结构（IFD0 / ExifIFD / InteropIFD / IFD1）
2. 只替换其中的 **GPS 子 IFD**，其余所有条目按原字节克隆保留
3. 重建 EXIF 段并插回原位置

因此能做到：**图像数据零改动、其他元数据零改动、缩略图完整保留**。

---

## ❓ 常见问题

**Q：为什么照片传到手机才能看位置？**
A：位置存在照片的 EXIF 里，Windows 资源管理器不显示 GPS 信息，手机相册会读出来并显示地图。

**Q：支持什么格式？**
A：只支持 JPG / JPEG。PNG 没有 EXIF 结构，HEIC 是苹果私有格式，都无法写入位置。

**Q：位置偏了几百米？**
A：坐标系选错了。高德/腾讯复制的选 GCJ-02，百度选 BD-09，谷歌/GPS 选 WGS-84。

**Q：网页版保存后文件时间变了？**
A：这是浏览器限制（下载文件的创建时间会被系统设为下载时刻），网页版无法避免。如需保持原文件时间，请用**桌面版**，或自行修改文件时间。

**Q：桌面版和网页版有什么区别？**

| 对比项 | 网页版 | 桌面版 |
|---|---|---|
| 打开方式 | 浏览器打开 html | 双击 exe |
| 地图选点 | ✅ 有 | ❌ 无 |
| 文件时间保持 | ❌ 浏览器限制 | ✅ 自动保持 |
| 覆盖原文件 | ❌ 仅另存 | ✅ 可选 |
| 可部署服务器 | ✅ 支持 | ❌ 不支持 |
| 体积 | 255 KB | 28 MB |

---

## 📄 许可

本项目仅供学习与个人使用。使用第三方库 Leaflet（BSD-2-Clause）与 piexif（MIT）。

---

## 🙏 致谢

- [Leaflet](https://leafletjs.com/) —— 开源地图库
- [piexif](https://github.com/hMatoba/Piexif) —— Python EXIF 读写库
