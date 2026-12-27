"""
Aktuelle Bildschirmgröße in Pixeln - quer 1280 x 720, hochkant 720 x 1280
(siehe layout_view.py). main.py setzt sie nach m5ui.init() aus LVGL;
Raster, Statusleiste und Burger-Menü lesen sie hier statt fester Zahlen.
"""

W = 1280
H = 720


def set_size(w, h):
    global W, H
    W, H = int(w), int(h)


def size():
    return W, H


def is_portrait():
    return H > W
