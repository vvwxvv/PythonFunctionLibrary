# -*- coding: utf-8 -*-
"""
to_svg.py

把一个文件夹里的图片 (PNG / JPG / WEBP) 批量转成干净的 SVG (矢量描摹)。

关键修复:
  很多 PNG 的形状其实存在 alpha(透明)通道里,RGB 全是黑的。
  vtracer 只看 RGB,于是把整张图当成黑色噪声去描,结果 SVG 里全是碎片。
  这里先把 alpha 压到白底 -> 二值化 -> 用 binary 模式描,只留主体形状。
  (JPG / WEBP 没有 alpha 也没关系,直接走 RGB。)

依赖:
  pip install vtracer pillow numpy

用法示例:
  # 转整个文件夹,SVG 存在每张图旁边
  python to_svg.py --input_dir  test

  # 指定输出文件夹(保留子目录结构)
  python to_svg.py --input_dir  my_imgs  --output_dir  svg_out

  # 只转顶层,不进子文件夹
  python to_svg.py --input_dir  test  --recursive false

  # 调噪:边缘太粗就调高 threshold;碎屑太多就调高 filter_speckle
  python to_svg.py --input_dir  test  --threshold 140  --filter_speckle 16
"""

import os
import sys
import tempfile
import argparse
from pathlib import Path

import numpy as np
import vtracer
from PIL import Image


# 支持的输入图片格式
IMAGE_EXTS = ("png", "jpg", "jpeg", "webp")


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------
def str2bool(v):
    """让 UI / 命令行传进来的 true/false/1/0 都能被正确识别。"""
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on", "是")


def prep_binary(src, threshold=128):
    """
    读图片,返回一张干净的黑白(黑主体/白底)临时 PNG 路径。
    临时文件走 ASCII 路径,避免 vtracer 读中文路径出错。
    """
    im = Image.open(src).convert("RGBA")   # jpg/webp 无 alpha 时自动补成不透明
    a = np.array(im)
    rgb = a[:, :, :3].astype(float)
    alpha = a[:, :, 3:4].astype(float) / 255.0

    # alpha 压到白底
    flat = (rgb * alpha + 255 * (1 - alpha)).astype(np.uint8)
    gray = np.array(Image.fromarray(flat).convert("L"))

    # 如果压完基本全白,说明形状只在 alpha 里 -> 直接用 alpha
    if gray.min() > 245:
        gray = (255 - a[:, :, 3]).astype(np.uint8)

    # 硬阈值 -> 纯黑白,抗锯齿的软边不会被拆成碎片
    binimg = np.where(gray < threshold, 0, 255).astype(np.uint8)

    tmp = tempfile.mktemp(suffix=".png")
    Image.fromarray(binimg).convert("RGB").save(tmp)
    return tmp


def trace_to_svg(bin_png, dst, filter_speckle=8):
    """
    描摹成 SVG。为了兼容中文输出路径,先描到 ASCII 临时 svg,再拷到目标。
    """
    tmp_svg = tempfile.mktemp(suffix=".svg")
    vtracer.convert_image_to_svg_py(
        bin_png,
        tmp_svg,
        colormode="binary",       # 单一黑色主体,不做彩色分层
        filter_speckle=filter_speckle,
        mode="spline",            # 平滑曲线;要硬边角就改 "polygon"
        corner_threshold=60,
        path_precision=8,
    )
    # 用二进制拷贝,支持中文目标路径
    with open(tmp_svg, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(data)
    os.remove(tmp_svg)


def collect_images(input_dir, recursive):
    """收集文件夹里所有支持的图片,大小写不敏感,顺序稳定。"""
    walker = input_dir.rglob("*") if recursive else input_dir.glob("*")
    imgs = [p for p in walker
            if p.is_file() and p.suffix.lower().lstrip(".") in IMAGE_EXTS]
    return sorted(imgs)


# --------------------------------------------------------------------------
# 批量
# --------------------------------------------------------------------------
def batch_to_svg(input_dir, output_dir=None, recursive=True,
                 threshold=128, filter_speckle=8):
    input_dir = Path(input_dir)
    output_dir = Path(output_dir) if output_dir else None

    imgs = collect_images(input_dir, recursive)
    if not imgs:
        print("没在 %s 找到图片 (支持 %s)" % (input_dir, "/".join(IMAGE_EXTS)))
        return []

    print("找到 %d 张图片" % len(imgs))
    saved = []

    for i, img in enumerate(imgs, 1):
        if output_dir:
            rel = img.relative_to(input_dir)             # 保留子目录结构
            svg = output_dir / rel.with_suffix(".svg")
            svg.parent.mkdir(parents=True, exist_ok=True)
        else:
            svg = img.with_suffix(".svg")                # 存在图片旁边

        tmp = None
        try:
            tmp = prep_binary(img, threshold=threshold)
            trace_to_svg(tmp, str(svg), filter_speckle=filter_speckle)
            saved.append(str(svg))
            print("[%d/%d] %s -> %s" % (i, len(imgs), img.name, svg))
        except Exception as e:
            print("[%d/%d] 失败 %s: %s" % (i, len(imgs), img.name, e))
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)

    print("完成,共导出 %d 个 SVG" % len(saved))
    return saved


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description="把文件夹里的图片 (PNG/JPG/WEBP) 批量转成干净 SVG。")
    ap.add_argument("--input_dir", required=True, help="输入图片文件夹")
    ap.add_argument("--output_dir", default="",
                    help="输出文件夹(留空则存在每张图旁边)")
    ap.add_argument("--recursive", default="true",
                    help="是否包含子文件夹 true/false (默认 true)")
    ap.add_argument("--threshold", type=int, default=128,
                    help="二值阈值 0-255,边缘太粗调高 (默认128)")
    ap.add_argument("--filter_speckle", type=int, default=8,
                    help="去噪强度,碎屑多就调高 (默认8)")
    args = ap.parse_args()

    if not os.path.isdir(args.input_dir):
        print("找不到文件夹:", args.input_dir)
        sys.exit(1)

    out = args.output_dir.strip() or None
    batch_to_svg(
        input_dir=args.input_dir,
        output_dir=out,
        recursive=str2bool(args.recursive),
        threshold=args.threshold,
        filter_speckle=args.filter_speckle,
    )


if __name__ == "__main__":
    main()