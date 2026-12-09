# -*- coding: utf-8 -*-
"""
GeoPhotoDesktop.py —— 照片坐标写入工具（桌面版）
单窗口操作：选照片 -> 填坐标/选来源 -> 保存（自动同步文件时间）
"""
import os
import sys
import ctypes
from ctypes import wintypes
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
# 顶层导入，确保 PyInstaller 能正确打包
# 优先使用随程序分发的 piexif 副本（同目录 piexif/），避免打包遗漏
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
try:
    import piexif
    HAS_PIEXIF = True
except ImportError:
    piexif = None
    HAS_PIEXIF = False
try:
    from PIL import Image as _PILImage
    HAS_PIL = True
except ImportError:
    _PILImage = None
    HAS_PIL = False
# 同目录模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exif_core
import coord_conv
APP_VERSION = 'v1.0.0'
# ============ 文件时间设置（Windows API） ============
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_HANDLE = (1 << 64) - 1
EPOCH_AS_FILETIME = 116444736000000000
HUNDREDS_OF_NANOSECONDS = 10000000
class FILETIME(ctypes.Structure):
    _fields_ = [('dwLowDateTime', wintypes.DWORD), ('dwHighDateTime', wintypes.DWORD)]
def set_file_times(path, dt):
    """把文件创建/修改/访问时间都设为 dt"""
    if sys.platform != 'win32':
        return False
    try:
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.HANDLE]
        k32.SetFileTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(FILETIME),
                                    ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
        h = k32.CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                            None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
        if h == INVALID_HANDLE or h is None:
            return False
        try:
            val = int(dt.timestamp() * HUNDREDS_OF_NANOSECONDS) + EPOCH_AS_FILETIME
            ft = FILETIME(val & 0xFFFFFFFF, val >> 32)
            return bool(k32.SetFileTime(h, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft)))
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False
def parse_exif_dt(s):
    """'YYYY:MM:DD HH:MM:SS' -> datetime"""
    if not s:
        return None
    for fmt in ('%Y:%m:%d %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None
# ============ 主窗口 ============
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('GeoPhoto 桌面版 ' + APP_VERSION)
        self.geometry('860x860')
        self.minsize(760, 820)
        self.configure(bg='#f5f6f8')
        self.photo_path = None
        self.photo_bytes = None
        self.exif_meta = {}
        self._last_coordsys = 'wgs84'   # 步骤③坐标系的上一次值，用于切换换算
        self._build_ui()
        self._center()
    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry('+%d+%d' % ((sw - w) // 2, (sh - h) // 3))
    # ---------- 界面 ----------
    def _build_ui(self):
        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass
        style.configure('TFrame', background='#f5f6f8')
        style.configure('Card.TFrame', background='#ffffff', relief='flat')
        style.configure('TLabel', background='#f5f6f8', foreground='#1a1d21',
                        font=('Microsoft YaHei UI', 10))
        style.configure('Card.TLabel', background='#ffffff', font=('Microsoft YaHei UI', 10))
        style.configure('Title.TLabel', background='#ffffff',
                        font=('Microsoft YaHei UI', 11, 'bold'))
        style.configure('Hint.TLabel', background='#ffffff', foreground='#8b95a3',
                        font=('Microsoft YaHei UI', 9))
        style.configure('TButton', font=('Microsoft YaHei UI', 10))
        style.configure('Primary.TButton', font=('Microsoft YaHei UI', 11, 'bold'))
        # 顶部标题
        head = tk.Frame(self, bg='#f5f6f8')
        head.pack(fill='x', padx=18, pady=(16, 8))
        tk.Label(head, text='📍', font=('Segoe UI Emoji', 22), bg='#f5f6f8').pack(side='left')
        tbox = tk.Frame(head, bg='#f5f6f8')
        tbox.pack(side='left', padx=10)
        tk.Label(tbox, text='照片坐标写入工具', font=('Microsoft YaHei UI', 15, 'bold'),
                 bg='#f5f6f8', fg='#1a1d21').pack(anchor='w')
        tk.Label(tbox, text='把位置写进照片，手机相册点开就能看地图',
                 font=('Microsoft YaHei UI', 9), bg='#f5f6f8', fg='#5b6470').pack(anchor='w')
        tk.Label(head, text='GeoPhoto 桌面版 ' + APP_VERSION, font=('Microsoft YaHei UI', 9, 'bold'),
                 bg='#eaf2ff', fg='#1557c0', padx=10, pady=4).pack(side='right')
        # 顶部三段说明卡片（左右拉通）
        notes = tk.Frame(self, bg='#f5f6f8')
        notes.pack(fill='x', padx=18, pady=(0, 10))
        def _tnum(bg, bd, fg, ico, title, body):
            card = tk.Frame(notes, bg=bg, highlightbackground=bd, highlightthickness=1)
            card.pack(fill='x', pady=(0, 6))
            row = tk.Frame(card, bg=bg)
            row.pack(fill='x', padx=12, pady=8)
            tk.Label(row, text=ico, font=('Segoe UI Emoji', 12), bg=bg, fg=fg)                .pack(side='left', anchor='n', padx=(0, 8))
            txt = tk.Frame(row, bg=bg)
            txt.pack(side='left', fill='x', expand=True)
            tk.Label(txt, text=title, font=('Microsoft YaHei UI', 9, 'bold'),
                     bg=bg, fg=fg, anchor='w', justify='left').pack(fill='x')
            tk.Label(txt, text=body, font=('Microsoft YaHei UI', 9),
                     bg=bg, fg=fg, anchor='w', justify='left', wraplength=760)                .pack(fill='x', pady=(1, 0))
        _tnum('#eef4ff', '#bcd2f7', '#2a4d80', '💡', '怎么在手机上看？',
              '照片传到手机 → 打开相册 → 点「详细信息」即显示地图；或上滑照片直接弹地图卡片（iPhone/华为/小米均支持）。')
        _tnum('#fffbf0', '#f4e2b8', '#7a5a12', '📌', '温馨提示',
              '只改位置，拍摄时间/相机/光圈等全部保留，文件创建时间也保持不变。')
        # 主体
        body = tk.Frame(self, bg='#f5f6f8')
        body.pack(fill='x', padx=18, pady=(0, 6))
        # --- 第一行：卡片1 + 卡片2 左右并排（省高度）---
        rowA = tk.Frame(body, bg='#f5f6f8')
        rowA.pack(fill='x', pady=(0, 10))
        rowA.columnconfigure(0, weight=1, uniform='ab')
        rowA.columnconfigure(1, weight=1, uniform='ab')
        # --- 卡片1：选照片 ---
        c1 = tk.Frame(rowA, bg='#ffffff', highlightbackground='#e3e6eb', highlightthickness=1)
        c1.grid(row=0, column=0, sticky='nsew', padx=(0, 5))
        h1 = tk.Frame(c1, bg='#ffffff')
        h1.pack(fill='x', padx=14, pady=(10, 6))
        tk.Label(h1, text='①', font=('Microsoft YaHei UI', 10, 'bold'), bg='#1f6feb',
                 fg='white', width=2).pack(side='left')
        tk.Label(h1, text=' 选择照片', font=('Microsoft YaHei UI', 10, 'bold'),
                 bg='#ffffff').pack(side='left')
        self.lbl_file = tk.Label(h1, text='未选择', font=('Microsoft YaHei UI', 9),
                                 bg='#ffffff', fg='#8b95a3')
        self.lbl_file.pack(side='right')
        r1 = tk.Frame(c1, bg='#ffffff')
        r1.pack(fill='x', padx=14, pady=(0, 12))
        ttk.Button(r1, text='📂 选择 JPG 照片', command=self.pick_photo).pack(side='left')
        self.lbl_meta = tk.Label(r1, text='', font=('Microsoft YaHei UI', 9),
                                 bg='#ffffff', fg='#5b6470')
        self.lbl_meta.pack(side='left', padx=12)
        # --- 卡片2：坐标来源 ---
        c2 = tk.Frame(rowA, bg='#ffffff', highlightbackground='#e3e6eb', highlightthickness=1)
        c2.grid(row=0, column=1, sticky='nsew', padx=(5, 0))
        h2 = tk.Frame(c2, bg='#ffffff')
        h2.pack(fill='x', padx=14, pady=(10, 6))
        tk.Label(h2, text='②', font=('Microsoft YaHei UI', 10, 'bold'), bg='#1f6feb',
                 fg='white', width=2).pack(side='left')
        tk.Label(h2, text=' 填写坐标来源', font=('Microsoft YaHei UI', 10, 'bold'),
                 bg='#ffffff').pack(side='left')
        tk.Label(h2, text='从哪个地图复制的', font=('Microsoft YaHei UI', 9),
                 bg='#ffffff', fg='#8b95a3').pack(side='right')
        g2 = tk.Frame(c2, bg='#ffffff')
        g2.pack(fill='x', padx=14, pady=(0, 12))
        tk.Label(g2, text='粘贴坐标', font=('Microsoft YaHei UI', 9), bg='#ffffff',
                 fg='#5b6470').grid(row=0, column=0, sticky='w')
        self.var_paste = tk.StringVar()
        e_paste = tk.Entry(g2, textvariable=self.var_paste, font=('Consolas', 10),
                           relief='solid', bd=1, highlightthickness=0)
        e_paste.grid(row=1, column=0, sticky='ew', pady=(3, 8), ipady=4)
        e_paste.bind('<KeyRelease>', lambda e: self.on_paste())
        self._attach_entry_menu(e_paste)
        tk.Label(g2, text='坐标来源', font=('Microsoft YaHei UI', 9), bg='#ffffff',
                 fg='#5b6470').grid(row=2, column=0, sticky='w')
        self.var_src = tk.StringVar(value='')
        cb_src = ttk.Combobox(g2, textvariable=self.var_src, state='readonly',
                              values=['请选择您是从哪个地图获取的坐标',
                                      '高德 / 腾讯地图（GCJ-02）',
                                      '百度地图（BD-09）',
                                      '谷歌地图 / GPS 设备（WGS-84）'],
                              font=('Microsoft YaHei UI', 10))
        cb_src.current(0)
        cb_src.grid(row=3, column=0, sticky='ew', pady=(3, 0))
        cb_src.bind('<<ComboboxSelected>>', lambda e: self.on_source_change())
        self.cb_src = cb_src
        g2.columnconfigure(0, weight=1)
        # --- 卡片3：写入信息确认 ---
        c3 = tk.Frame(body, bg='#ffffff', highlightbackground='#e3e6eb', highlightthickness=1)
        c3.pack(fill='x', pady=(0, 10))
        h3 = tk.Frame(c3, bg='#ffffff')
        h3.pack(fill='x', padx=14, pady=(10, 6))
        tk.Label(h3, text='③', font=('Microsoft YaHei UI', 10, 'bold'), bg='#1f6feb',
                 fg='white', width=2).pack(side='left')
        tk.Label(h3, text=' 写入信息确认', font=('Microsoft YaHei UI', 10, 'bold'),
                 bg='#ffffff').pack(side='left')
        tk.Label(h3, text='最终写入照片的值', font=('Microsoft YaHei UI', 9),
                 bg='#ffffff', fg='#8b95a3').pack(side='right')
        g3 = tk.Frame(c3, bg='#ffffff')
        g3.pack(fill='x', padx=14, pady=(0, 10))
        # 纬度 / 经度：只读显示框（由步骤②换算而来，不可手输）
        tk.Label(g3, text='纬度 LAT（最终写入值）', font=('Microsoft YaHei UI', 9),
                 bg='#ffffff', fg='#5b6470').grid(row=0, column=0, sticky='w')
        tk.Label(g3, text='经度 LNG（最终写入值）', font=('Microsoft YaHei UI', 9),
                 bg='#ffffff', fg='#5b6470').grid(row=0, column=1, sticky='w', padx=(10, 0))
        self.var_lat = tk.StringVar(value='请先在步骤②填写坐标')
        self.var_lng = tk.StringVar(value='请先在步骤②填写坐标')
        ro_lat = tk.Label(g3, textvariable=self.var_lat, font=('Consolas', 11, 'bold'),
                          bg='#f7f8fa', fg='#5b6470', relief='solid', bd=1,
                          anchor='w', padx=8, height=1)
        ro_lat.grid(row=1, column=0, sticky='ew', pady=(3, 0), ipady=3)
        ro_lng = tk.Label(g3, textvariable=self.var_lng, font=('Consolas', 11, 'bold'),
                          bg='#f7f8fa', fg='#5b6470', relief='solid', bd=1,
                          anchor='w', padx=8, height=1)
        ro_lng.grid(row=1, column=1, sticky='ew', pady=(3, 0), padx=(10, 0), ipady=3)
        self.ro_lat, self.ro_lng = ro_lat, ro_lng
        # 海拔：仍可输入
        tk.Label(g3, text='海拔（米，选填）', font=('Microsoft YaHei UI', 9), bg='#ffffff',
                 fg='#5b6470').grid(row=0, column=2, sticky='w', padx=(10, 0))
        self.var_alt = tk.StringVar()
        e_alt = tk.Entry(g3, textvariable=self.var_alt, font=('Consolas', 10),
                         relief='solid', bd=1, highlightthickness=0)
        e_alt.grid(row=1, column=2, sticky='ew', pady=(3, 0), padx=(10, 0), ipady=4)
        self._attach_entry_menu(e_alt)
        g3.columnconfigure(0, weight=1)
        g3.columnconfigure(1, weight=1)
        g3.columnconfigure(2, weight=1)
        # 默认写入提示（替代原坐标系下拉）
        tk.Label(c3, text='🌐 默认写入 WGS-84 国标值（手机相册通用），上方经纬度由步骤②自动换算而来，即最终写入值',
                 font=('Microsoft YaHei UI', 9), bg='#eef4ff', fg='#1a4f9c',
                 justify='left', anchor='w', padx=10, pady=6).pack(
            fill='x', padx=14, pady=(4, 10))
        # --- 卡片4：保存 ---
        c4 = tk.Frame(body, bg='#ffffff', highlightbackground='#e3e6eb', highlightthickness=1)
        c4.pack(fill='x')
        h4 = tk.Frame(c4, bg='#ffffff')
        h4.pack(fill='x', padx=14, pady=(10, 6))
        tk.Label(h4, text='④', font=('Microsoft YaHei UI', 10, 'bold'), bg='#1f6feb',
                 fg='white', width=2).pack(side='left')
        tk.Label(h4, text=' 保存照片', font=('Microsoft YaHei UI', 10, 'bold'),
                 bg='#ffffff').pack(side='left')
        tk.Label(h4, text='自动同步文件时间', font=('Microsoft YaHei UI', 9),
                 bg='#ffffff', fg='#8b95a3').pack(side='right')
        g4 = tk.Frame(c4, bg='#ffffff')
        g4.pack(fill='x', padx=14, pady=(0, 12))
        self.var_overwrite = tk.BooleanVar(value=False)
        ttk.Checkbutton(g4, text='直接覆盖原文件（不勾选则另存为 _geo.jpg）',
                        variable=self.var_overwrite).pack(anchor='w', pady=(0, 8))
        self.btn_save = ttk.Button(g4, text='💾 写入坐标并保存', style='Primary.TButton',
                                   command=self.do_save)
        self.btn_save.pack(fill='x', ipady=6)
        status_wrap = tk.Frame(g4, bg='#ffffff')
        status_wrap.pack(fill='x', pady=(8, 0))
        self.txt_status = tk.Text(status_wrap, height=3, wrap='word',
                                  font=('Microsoft YaHei UI', 9),
                                  bg='#f7f8fa', fg='#0f9d58', relief='solid', bd=1,
                                  highlightthickness=0, padx=8, pady=6)
        self.txt_status.pack(side='left', fill='both', expand=True)
        sb = ttk.Scrollbar(status_wrap, orient='vertical', command=self.txt_status.yview)
        sb.pack(side='right', fill='y')
        self.txt_status.configure(yscrollcommand=sb.set, state='disabled')
        # 底部说明（页脚）：红色，body 内所有卡片之后自然排列
        tk.Label(body, text='照片全程在本机处理，不上传任何数据 · 只修改位置信息，拍摄参数与缩略图全部保留',
                 font=('Microsoft YaHei UI', 9), bg='#f5f6f8', fg='#d93025').pack(pady=(8, 0))
        tk.Label(body, text='Generated by cloudrise',
                 font=('Microsoft YaHei UI', 8), bg='#f5f6f8', fg='#a8b1bd').pack(pady=(0, 4))
    # ---------- 事件 ----------
    def _attach_entry_menu(self, entry):
        """给输入框绑定右键菜单（剪切/复制/粘贴/全选）"""
        menu = tk.Menu(entry, tearoff=0)
        menu.add_command(label='剪切', accelerator='Ctrl+X',
                         command=lambda: entry.event_generate('<<Cut>>'))
        menu.add_command(label='复制', accelerator='Ctrl+C',
                         command=lambda: entry.event_generate('<<Copy>>'))
        menu.add_command(label='粘贴', accelerator='Ctrl+V',
                         command=lambda: entry.event_generate('<<Paste>>'))
        menu.add_separator()
        menu.add_command(label='全选', accelerator='Ctrl+A',
                         command=lambda: self._select_all(entry))
        menu.add_command(label='清空', command=lambda: entry.delete(0, 'end'))
        def popup(event):
            try:
                entry.focus_set()
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
        entry.bind('<Button-3>', popup)
        # 键盘快捷键
        entry.bind('<Control-a>', lambda e: (self._select_all(entry), 'break')[1])
        entry.bind('<Control-A>', lambda e: (self._select_all(entry), 'break')[1])
    @staticmethod
    def _select_all(entry):
        entry.selection_range(0, 'end')
        entry.icursor('end')
    def show_coords(self, la, ln):
        """把最终 WGS-84 真值显示到步骤③只读框"""
        if la is None or ln is None:
            self.var_lat.set('请先在步骤②填写坐标')
            self.var_lng.set('请先在步骤②填写坐标')
            self.ro_lat.config(fg='#5b6470')
            self.ro_lng.config(fg='#5b6470')
            return
        self.var_lat.set('%.6f' % la)
        self.var_lng.set('%.6f' % ln)
        self.ro_lat.config(fg='#0f9d58')
        self.ro_lng.config(fg='#0f9d58')
    def pick_photo(self):
        p = filedialog.askopenfilename(
            title='选择 JPG 照片',
            filetypes=[('JPEG 照片', '*.jpg *.jpeg'), ('所有文件', '*.*')])
        if not p:
            return
        if not p.lower().endswith(('.jpg', '.jpeg')):
            messagebox.showwarning('格式不支持',
                                   '请选择 JPG / JPEG 格式的照片。\n\n'
                                   'PNG、HEIC 等格式无法写入位置信息。')
            return
        try:
            with open(p, 'rb') as f:
                data = f.read()
        except Exception as e:
            messagebox.showerror('读取失败', str(e))
            return
        self.photo_path = p
        self.photo_bytes = data
        self.exif_meta = exif_core.read_exif_meta(data)
        # 换图即归零：清空上一张照片残留的坐标、来源、缓存，避免状态串味
        self.var_paste.set('')
        self.var_alt.set('')
        self.var_src.set('请选择您是从哪个地图获取的坐标')
        self.cb_src.current(0)
        self._wgs = None
        self.show_coords(None, None)
        name = os.path.basename(p)
        self.lbl_file.config(text=name, fg='#1a1d21')
        # 尺寸
        try:
            import io as _io
            im = _PILImage.open(_io.BytesIO(data))
            dim = '%d × %d' % im.size
        except Exception:
            dim = '—'
        size_kb = len(data) / 1024
        meta_txt = '%s · %.0f KB' % (dim, size_kb)
        if self.exif_meta.get('make'):
            meta_txt += ' · ' + str(self.exif_meta['make'])
        self.lbl_meta.config(text=meta_txt)
        # 读取原图信息：拍摄时间 + 坐标，明确告诉用户哪些会被保留
        orig_dt = self.exif_meta.get('datetime') or ''
        old = exif_core.read_gps(data)
        info_lines = []
        # 判断这张图有没有 EXIF 结构（决定走 patch 还是 new）
        has_exif_struct = exif_core.find_exif_segment(data) is not None
        if orig_dt:
            info_lines.append('📷 原拍摄时间：%s（将保持不变）' % orig_dt)
        elif has_exif_struct:
            # 有 EXIF 结构但没写时间 → patch 模式只改 GPS，不会补时间
            info_lines.append('📷 原图无拍摄时间（本次只改坐标，不会补写拍摄时间）')
        else:
            # 完全无 EXIF：只加坐标，不补写任何时间
            info_lines.append('📷 原图无拍摄时间（本次只加坐标，不会补写拍摄时间）')
        # 坐标输入区一律留空，等用户填新坐标（这是"修改坐标"工具，不是查看器）
        self.show_coords(None, None)
        if old:
            # 原坐标只作参考显示，绝不自动填入输入框
            info_lines.append('📍 原坐标：%.6f, %.6f（仅供参考，请在第②步填写新坐标）'
                              % (old[0], old[1]))
            info_lines.append('✅ 其余参数（相机型号、光圈快门等）一律不改动')
            self.set_status('\n'.join(info_lines), '#d97706')
        else:
            info_lines.append('📍 原图无坐标，本次将新增位置信息')
            info_lines.append('✅ 其余参数（相机型号、光圈快门等）一律不改动')
            self.set_status('\n'.join(info_lines), '#0f9d58')
    def current_source(self):
        """返回 'gcj02'/'bd09'/'wgs84'；未选择时返回 None"""
        i = self.cb_src.current()
        # 索引 0 是提示项，1~3 才是真实选项
        return ['gcj02', 'bd09', 'wgs84'][i - 1] if i >= 1 else None
    def on_paste(self):
        txt = self.var_paste.get().strip()
        if not txt:
            return
        import re
        txt2 = txt.replace('，', ',').replace('、', ',').replace('；', ',')
        nums = re.findall(r'-?\d+(?:\.\d+)?', txt2)
        if len(nums) < 2:
            return
        try:
            la, ln = float(nums[0]), float(nums[1])
        except ValueError:
            return
        up = txt2.upper()
        if 'S' in up and not nums[0].startswith('-'):
            la = -abs(la)
        if 'W' in up and not nums[1].startswith('-'):
            ln = -abs(ln)
        if not (-90 <= la <= 90 and -180 <= ln <= 180):
            return
        # 按来源换算成 WGS-84
        src = self.current_source()
        if not src:
            # 还没选来源：不换算，提示用户先选来源
            self.show_coords(None, None)
            self.set_status('请先在上方「坐标来源」里选择这个坐标是从哪个地图获取的', '#d97706')
            return
        w = coord_conv.to_wgs84(la, ln, src)
        self._wgs = (w[0], w[1])   # 缓存最终写入真值
        self.show_coords(w[0], w[1])
        self.set_status('坐标已解析：%.6f, %.6f（已换算为 WGS-84）' % (w[0], w[1]), '#0f9d58')
    def on_source_change(self):
        if self.var_paste.get().strip():
            self.on_paste()
    def _parse_lat_lng(self):
        # 优先取粘贴换算时缓存的 WGS-84 真值
        cached = getattr(self, '_wgs', None)
        if cached:
            la, ln = cached
            if -90 <= la <= 90 and -180 <= ln <= 180:
                return la, ln
        # 兜底：解析只读框文本（回填旧GPS时也走这里）
        try:
            la = float(self.var_lat.get().strip())
            ln = float(self.var_lng.get().strip())
        except (ValueError, AttributeError):
            return None, None
        if not (-90 <= la <= 90 and -180 <= ln <= 180):
            return None, None
        return la, ln
    def set_status(self, msg, color='#0f9d58'):
        """写入结果提示框（只读文本框，内容完整可见）"""
        try:
            self.txt_status.configure(state='normal')
            self.txt_status.delete('1.0', 'end')
            self.txt_status.insert('1.0', msg)
            self.txt_status.configure(fg=color, state='disabled')
        except Exception:
            pass
    # ---------- 保存 ----------
    def do_save(self):
        if not self.photo_bytes:
            messagebox.showwarning('还没选照片', '请先点击「选择 JPG 照片」。')
            return
        # 校验：步骤②必须选来源
        if not self.current_source():
            messagebox.showwarning('请选择坐标来源',
                                   '请在第 ② 步「坐标来源」里，选择这个坐标是从哪个地图复制的。')
            return
        la, ln = self._parse_lat_lng()
        if la is None:
            messagebox.showwarning('还没有有效坐标',
                                   '请先在第 ② 步粘贴坐标并选择地图来源，\n'
                                   '或在地图上点选位置。')
            return
        # 只读框显示的即 WGS-84 真值，直接写入照片
        alt = None
        alt_txt = self.var_alt.get().strip()
        if alt_txt:
            try:
                alt = float(alt_txt)
            except ValueError:
                messagebox.showwarning('海拔无效', '海拔请填写数字，或留空。')
                return
        # 记录原文件三个时间（创建/修改/访问），保存后要原样还原
        src_ctime = None
        src_times = None
        try:
            st0 = os.stat(self.photo_path)
            src_times = (st0.st_atime, st0.st_mtime, st0.st_ctime)
            ctime = getattr(st0, 'st_ctime', None) or getattr(st0, 'st_mtime', None)
            if ctime:
                src_ctime = datetime.fromtimestamp(ctime)
        except Exception:
            src_times = None
            src_ctime = None
        try:
            out, mode = exif_core.patch_gps(self.photo_bytes, la, ln, alt)
            if out is None:
                # 原图无 EXIF：只有原图本来有拍摄时间才写时间，否则只加坐标
                has_dt = bool(self.exif_meta.get('datetime'))
                out = self._build_new_exif(la, ln, alt, file_dt=src_ctime,
                                           write_time=has_dt)
                mode = 'new'
        except Exception as e:
            messagebox.showerror('写入失败', '处理照片时出错：\n%s' % e)
            return
        # 决定保存路径
        if self.var_overwrite.get():
            if not messagebox.askyesno('确认覆盖',
                                       '将直接覆盖原文件：\n%s\n\n覆盖后无法恢复，确定继续吗？'
                                       % os.path.basename(self.photo_path)):
                return
            dst = self.photo_path
        else:
            # 让用户自己选保存位置和文件名
            base = os.path.splitext(self.photo_path)[0]
            default_name = os.path.basename(base) + '_geo.jpg'
            dst = filedialog.asksaveasfilename(
                title='选择保存位置',
                defaultextension='.jpg',
                initialfile=default_name,
                initialdir=os.path.dirname(self.photo_path),
                filetypes=[('JPEG 照片', '*.jpg *.jpeg'), ('所有文件', '*.*')])
            if not dst:
                # 用户取消
                self.set_status('已取消保存', '#8b95a3')
                return
            if not dst.lower().endswith(('.jpg', '.jpeg')):
                dst += '.jpg'
        try:
            with open(dst, 'wb') as f:
                f.write(out)
        except Exception as e:
            messagebox.showerror('保存失败', str(e))
            return
        # 还原文件时间：一律保持原文件的创建/修改/访问时间不变
        time_ok = False
        time_err = ''
        if src_times:
            try:
                os.utime(dst, (src_times[0], src_times[1]))   # 访问+修改
            except Exception as e:
                time_err = '修改/访问时间还原失败：%s' % e
            # 创建时间（Windows 需 ctypes）
            try:
                cdt = datetime.fromtimestamp(src_times[2])
                ok_c = set_file_times(dst, cdt)
                if not ok_c:
                    time_err = (time_err + '；' if time_err else '') + '创建时间还原失败'
            except Exception as e:
                time_err = (time_err + '；' if time_err else '') + '创建时间还原异常：%s' % e
            time_ok = not time_err
        else:
            time_err = '未能读取原文件时间' 
        # 结果提示（分行清晰，完整显示）
        lines = []
        lines.append('✅ 保存成功')
        lines.append('文件：%s' % dst)
        pos = '位置：%.6f, %.6f（WGS-84）' % (la, ln)
        if alt is not None:
            pos += '，海拔 %.1f 米' % alt
        lines.append(pos)
        if mode == 'patched':
            lines.append('说明：仅修改位置信息，原图拍摄参数与缩略图全部保留')
        else:
            lines.append('说明：原图无坐标，已新建位置信息（未补写拍摄时间）')
        if time_ok and src_times:
            lines.append('文件时间：创建/修改时间已保持原样（%s）'
                         % datetime.fromtimestamp(src_times[2]).strftime('%Y-%m-%d %H:%M:%S'))
        elif time_err:
            lines.append('⚠️ 文件时间：%s' % time_err)
        msg = '\n'.join(lines)
        self.set_status(msg, '#0f9d58')
        messagebox.showinfo('完成', msg)
    def _build_new_exif(self, la, ln, alt, file_dt=None, write_time=True):
        """原图无 EXIF 时新建 EXIF。write_time=False 时只写坐标，不写任何时间字段"""
        import io as _io
        if not HAS_PIEXIF:
            raise RuntimeError(
                '缺少 piexif 组件，无法为无 EXIF 的照片新建位置信息。\n'
                '请改用网页版（GeoPhoto.html），或联系管理员更新程序。')
        im = _PILImage.open(_io.BytesIO(self.photo_bytes))
        buf = _io.BytesIO()
        im.save(buf, 'JPEG', quality=95)
        tmp = buf.getvalue()
        def dms(v):
            a = abs(v)
            d = int(a)
            mf = (a - d) * 60
            m = int(mf)
            s = int(round((mf - m) * 60 * 10000))
            return ((d, 1), (m, 1), (s, 10000))
        gps = {
            piexif.GPSIFD.GPSVersionID: (2, 3, 0, 0),
            piexif.GPSIFD.GPSLatitudeRef: b'N' if la >= 0 else b'S',
            piexif.GPSIFD.GPSLatitude: dms(la),
            piexif.GPSIFD.GPSLongitudeRef: b'E' if ln >= 0 else b'W',
            piexif.GPSIFD.GPSLongitude: dms(ln),
        }
        if alt is not None:
            gps[piexif.GPSIFD.GPSAltitudeRef] = 1 if alt < 0 else 0
            gps[piexif.GPSIFD.GPSAltitude] = (int(round(abs(alt) * 100)), 100)
        if write_time:
            # 原图有拍摄时间：写入时间字段
            base_dt = file_dt or datetime.now()
            now = base_dt.strftime('%Y:%m:%d %H:%M:%S').encode()
            exif = {
                '0th': {piexif.ImageIFD.DateTime: now},
                'Exif': {piexif.ExifIFD.DateTimeOriginal: now,
                         piexif.ExifIFD.DateTimeDigitized: now},
                'GPS': gps, '1st': {}, 'thumbnail': None,
            }
        else:
            # 原图无拍摄时间：只写坐标，不写任何时间字段
            exif = {
                '0th': {},
                'Exif': {},
                'GPS': gps, '1st': {}, 'thumbnail': None,
            }
        exif_bytes = piexif.dump(exif)
        # piexif.insert 需要输出文件路径，用临时文件中转
        import tempfile
        fd, tmp_in = tempfile.mkstemp(suffix='.jpg')
        os.close(fd)
        fd2, tmp_out = tempfile.mkstemp(suffix='.jpg')
        os.close(fd2)
        try:
            with open(tmp_in, 'wb') as f:
                f.write(tmp)
            piexif.insert(exif_bytes, tmp_in, tmp_out)
            with open(tmp_out, 'rb') as f:
                return f.read()
        finally:
            for t in (tmp_in, tmp_out):
                try:
                    os.remove(t)
                except Exception:
                    pass
def main():
    # 启动自检：缺关键组件时明确提示，而不是运行到一半才崩
    missing = []
    if not HAS_PIEXIF:
        missing.append('piexif')
    if not HAS_PIL:
        missing.append('Pillow')
    if missing:
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                '组件缺失',
                '程序缺少必要组件：' + '、'.join(missing) + '\n\n'
                '这通常是打包不完整导致的。\n'
                '请使用网页版（GeoPhoto.html），或联系管理员重新获取程序。')
            root.destroy()
        except Exception:
            pass
        return
    if sys.platform == 'win32':
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    app = App()
    app.mainloop()
if __name__ == '__main__':
    main()