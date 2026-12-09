# -*- coding: utf-8 -*-
"""coord_conv.py —— 坐标系转换（WGS-84 / GCJ-02 / BD-09）"""
import math
PI = math.pi
A = 6378245.0
EE = 0.00669342162296594323
X_PI = PI * 3000.0 / 180.0
def out_of_china(lat, lng):
    return not (73.66 < lng < 135.05 and 3.86 < lat < 53.55)
def _tlat(x, y):
    r = -100 + 2*x + 3*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x))
    r += (20*math.sin(6*x*PI) + 20*math.sin(2*x*PI)) * 2/3
    r += (20*math.sin(y*PI) + 40*math.sin(y/3*PI)) * 2/3
    r += (160*math.sin(y/12*PI) + 320*math.sin(y*PI/30)) * 2/3
    return r
def _tlng(x, y):
    r = 300 + x + 2*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x))
    r += (20*math.sin(6*x*PI) + 20*math.sin(2*x*PI)) * 2/3
    r += (20*math.sin(x*PI) + 40*math.sin(x/3*PI)) * 2/3
    r += (150*math.sin(x/12*PI) + 300*math.sin(x/30*PI)) * 2/3
    return r
def wgs84_to_gcj02(lat, lng):
    if out_of_china(lat, lng):
        return lat, lng
    dlat = _tlat(lng - 105.0, lat - 35.0)
    dlng = _tlng(lng - 105.0, lat - 35.0)
    rad = lat / 180.0 * PI
    magic = 1 - EE * math.sin(rad) ** 2
    sq = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((A * (1 - EE)) / (magic * sq) * PI)
    dlng = (dlng * 180.0) / (A / sq * math.cos(rad) * PI)
    return lat + dlat, lng + dlng
def gcj02_to_wgs84(lat, lng):
    if out_of_china(lat, lng):
        return lat, lng
    wlat, wlng = lat, lng
    for _ in range(8):
        gl, gg = wgs84_to_gcj02(wlat, wlng)
        wlat += lat - gl
        wlng += lng - gg
    return wlat, wlng
def bd09_to_gcj02(lat, lng):
    x, y = lng - 0.0065, lat - 0.006
    z = math.sqrt(x*x + y*y) - 0.00002 * math.sin(y * X_PI)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * X_PI)
    return z * math.sin(theta), z * math.cos(theta)
def gcj02_to_bd09(lat, lng):
    z = math.sqrt(lng*lng + lat*lat) + 0.00002 * math.sin(lat * X_PI)
    theta = math.atan2(lat, lng) + 0.000003 * math.cos(lng * X_PI)
    return z * math.sin(theta) + 0.006, z * math.cos(theta) + 0.0065
def to_wgs84(lat, lng, sys_name):
    """任意坐标系 -> WGS-84"""
    if sys_name == 'gcj02':
        return gcj02_to_wgs84(lat, lng)
    if sys_name == 'bd09':
        g = bd09_to_gcj02(lat, lng)
        return gcj02_to_wgs84(g[0], g[1])
    return lat, lng
def from_wgs84(lat, lng, sys_name):
    """WGS-84 -> 任意坐标系"""
    if sys_name == 'gcj02':
        return wgs84_to_gcj02(lat, lng)
    if sys_name == 'bd09':
        g = wgs84_to_gcj02(lat, lng)
        return gcj02_to_bd09(g[0], g[1])
    return lat, lng