#!/usr/bin/env python3
"""
image_grid.py — 生成自适应缩略图网格（生产级纯函数 CLI）

用法:
    image_grid.py /path/to/images                     # 使用默认尺寸 1920x1080
    image_grid.py /path/to/images --auto              # 自动计算最佳尺寸
    image_grid.py /path/to/images --width 1920 --height 1080
    image_grid.py /path/to/images --auto --aspect-ratio 4:3 --min-size 150
    image_grid.py /path/to/images --bg-color '#1a1a1a' --output grid.jpg --quality 90
"""

import os
import sys
import math
import argparse
import logging
from typing import Optional, Tuple, List, Callable
from PIL import Image

# ---------- 默认配置 ----------
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_ORIENTATION = 'horizontal'          # 'horizontal' 或 'vertical'
DEFAULT_MIN_CELL_SIZE = 200                 # 像素
DEFAULT_MARGIN = 10                         # 像素
DEFAULT_BG_COLOR = (255, 255, 255)          # 白色
DEFAULT_QUALITY = 95                        # JPEG/WEBP 质量 (1-100)
DEFAULT_ASPECT_RATIO = (16, 9)              # 自动尺寸时的目标宽高比
DEFAULT_OVERWRITE = True                    # 覆盖已有文件
# --------------------------------------

# 配置日志
logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


def parse_color(color_str: str) -> Tuple[int, int, int]:
    """
    解析颜色字符串为 (R,G,B) 元组。
    支持格式：
        - '#FFFFFF' 或 '#fff'
        - '255,255,255'
        - 'white' (常见颜色名)
    如果无法解析，返回默认白色并记录警告。
    """
    color_str = color_str.strip()
    # 尝试十六进制
    if color_str.startswith('#'):
        hex_str = color_str.lstrip('#')
        if len(hex_str) == 6:
            return tuple(int(hex_str[i:i+2], 16) for i in (0, 2, 4))
        elif len(hex_str) == 3:
            return tuple(int(c*2, 16) for c in hex_str)
        else:
            logger.warning(f"无效的十六进制颜色 '{color_str}'，使用默认白色")
            return DEFAULT_BG_COLOR
    # 尝试 RGB 三元组
    if ',' in color_str:
        parts = color_str.split(',')
        if len(parts) == 3:
            try:
                return tuple(int(p.strip()) for p in parts)
            except ValueError:
                pass
    # 尝试常见颜色名（简单映射）
    color_map = {
        'white': (255,255,255), 'black': (0,0,0), 'red': (255,0,0),
        'green': (0,255,0), 'blue': (0,0,255), 'gray': (128,128,128),
        'grey': (128,128,128), 'yellow': (255,255,0), 'cyan': (0,255,255),
        'magenta': (255,0,255)
    }
    if color_str.lower() in color_map:
        return color_map[color_str.lower()]
    logger.warning(f"无法解析颜色 '{color_str}'，使用默认白色")
    return DEFAULT_BG_COLOR


def parse_aspect_ratio(ratio_str: str) -> Tuple[int, int]:
    """解析 '16:9' 或 '4:3' 等格式为 (宽, 高) 整数元组。"""
    parts = ratio_str.split(':')
    if len(parts) != 2:
        raise ValueError("宽高比格式应为 '宽度:高度'，例如 '16:9'")
    try:
        return (int(parts[0]), int(parts[1]))
    except ValueError:
        raise ValueError("宽高比必须为整数，例如 '16:9'")


def compute_auto_size(
    num_images: int,
    min_cell_size: int,
    margin: int,
    target_aspect: Tuple[int, int] = (16, 9)
) -> Tuple[int, int]:
    """
    计算能容纳 `num_images` 张图片且每格 >= min_cell_size 的最小画布尺寸，
    并尽可能接近目标宽高比。

    返回 (width, height) 整数。
    """
    target_w, target_h = target_aspect
    best_area = float('inf')
    best_size = (DEFAULT_WIDTH, DEFAULT_HEIGHT)

    for cols in range(1, num_images + 1):
        rows = math.ceil(num_images / cols)
        # 满足最低尺寸要求的最小宽高
        min_width = cols * min_cell_size + (cols - 1) * margin
        min_height = rows * min_cell_size + (rows - 1) * margin

        # 调整宽高以匹配目标比例（只扩大不缩小）
        # 当前比例
        cur_ratio = min_width / min_height
        target_ratio = target_w / target_h

        if cur_ratio > target_ratio:
            # 太宽 → 增加高度
            width = min_width
            height = max(min_height, width / target_ratio)
        else:
            # 太高或正好 → 增加宽度
            height = min_height
            width = max(min_width, height * target_ratio)

        # 取整（向上取整保证满足约束）
        width = math.ceil(width)
        height = math.ceil(height)

        # 确保偶数和常见尺寸对齐（可选），但保留原样。

        area = width * height
        if area < best_area:
            best_area = area
            best_size = (width, height)

    return best_size


def make_image_grid(
    folder_path: str,
    output_width: Optional[int] = None,
    output_height: Optional[int] = None,
    orientation: str = DEFAULT_ORIENTATION,
    min_cell_size: int = DEFAULT_MIN_CELL_SIZE,
    margin: int = DEFAULT_MARGIN,
    bg_color: Tuple[int, int, int] = DEFAULT_BG_COLOR,
    output_file: Optional[str] = None,
    auto_size: bool = False,
    quality: int = DEFAULT_QUALITY,
    aspect_ratio: Tuple[int, int] = DEFAULT_ASPECT_RATIO,
    overwrite: bool = DEFAULT_OVERWRITE,
    progress_callback: Optional[Callable[[int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None
) -> str:
    """
    读取文件夹内所有图片，生成一张占满页面的自适应缩略图网格。

    参数:
        folder_path      : 图片文件夹路径
        output_width     : 画布宽度 (px)，若 auto_size=True 则忽略
        output_height    : 画布高度 (px)，若 auto_size=True 则忽略
        orientation      : 'horizontal' 或 'vertical'（交换宽高）
        min_cell_size    : 每个缩略图格子的最小尺寸（宽高均不小于）
        margin           : 格子间距 (px)
        bg_color         : 背景颜色 RGB 元组
        output_file      : 输出文件路径（默认在文件夹内生成 image_grid.png）
        auto_size        : 若为 True，自动计算最优画布尺寸，忽略 width/height
        quality          : JPEG/WEBP 保存质量 (1-100)，默认 95
        aspect_ratio     : 自动尺寸时目标宽高比 (宽, 高)，默认 (16,9)
        overwrite        : 若输出文件已存在是否覆盖，默认 True
        progress_callback: 进度回调函数，接受 int (0-100)，可选
        cancel_check     : 取消检查函数，返回 True 表示取消，可选

    返回:
        输出文件的完整路径

    异常:
        ValueError: 输入无效或无图片
        InterruptedError: 用户取消
        OSError: 文件写入失败
    """
    # 验证文件夹
    if not os.path.isdir(folder_path):
        raise ValueError(f"文件夹不存在: {folder_path}")

    # 收集图片文件
    exts = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp')
    image_files = []
    for f in os.listdir(folder_path):
        if f.lower().endswith(exts):
            image_files.append(os.path.join(folder_path, f))
    image_files.sort()

    if not image_files:
        raise ValueError("文件夹中没有找到支持的图片文件。")

    # 加载图片（延迟加载，但为了获取尺寸我们需要读取）
    images = []
    for path in image_files:
        try:
            img = Image.open(path)
            # 强制加载（对于某些格式可能需要）
            img.load()
            images.append(img)
        except Exception as e:
            logger.warning(f"跳过无法加载的文件 {path}: {e}")

    if not images:
        raise ValueError("没有可用的有效图片。")

    n = len(images)

    # 处理方向
    if orientation.lower() == 'vertical':
        # 如果是自动尺寸，交换目标宽高比
        if auto_size:
            aspect_ratio = (aspect_ratio[1], aspect_ratio[0])
        else:
            if output_width is not None and output_height is not None:
                output_width, output_height = output_height, output_width

    # 自动尺寸
    if auto_size:
        output_width, output_height = compute_auto_size(
            num_images=n,
            min_cell_size=min_cell_size,
            margin=margin,
            target_aspect=aspect_ratio
        )
        logger.info(f"自动尺寸计算结果: {output_width}x{output_height}")
    else:
        # 使用给定或默认尺寸
        if output_width is None:
            output_width = DEFAULT_WIDTH
        if output_height is None:
            output_height = DEFAULT_HEIGHT

    # 再次确保方向（如果 orientation=vertical 但指定了宽高，已在上面交换）
    if orientation.lower() == 'vertical' and not auto_size:
        # 已经交换过，但如果是用户指定宽高且在之前已经交换，这里不再重复
        pass

    # 计算最优网格
    best_cols = 1
    best_rows = n
    best_score = -1

    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        cell_w = (output_width - (cols - 1) * margin) / cols
        cell_h = (output_height - (rows - 1) * margin) / rows

        if cell_w < min_cell_size or cell_h < min_cell_size:
            continue

        # 评分：最大化最小尺寸，其次使行列更均衡（更接近正方形）
        score = min(cell_w, cell_h)
        # 轻微惩罚行列差异大
        penalty = abs(cols - rows) * 0.1
        score -= penalty
        if score > best_score:
            best_score = score
            best_cols = cols
            best_rows = rows

    if best_score < 0:
        raise ValueError(
            f"页面 ({output_width}x{output_height}) 太小，无法放下 {n} 张图片且每张至少 {min_cell_size}px。"
        )

    cols, rows = best_cols, best_rows
    cell_w = int((output_width - (cols - 1) * margin) / cols)
    cell_h = int((output_height - (rows - 1) * margin) / rows)

    logger.info(f"网格布局: {cols} 列 x {rows} 行, 格子尺寸 {cell_w}x{cell_h}")

    # 创建画布
    canvas = Image.new('RGB', (output_width, output_height), bg_color)

    # 粘贴缩略图
    x, y = 0, 0
    total = n
    for idx, img in enumerate(images):
        if cancel_check is not None and cancel_check():
            raise InterruptedError("用户取消操作")

        thumb = img.copy()
        thumb.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)

        offset_x = (cell_w - thumb.width) // 2
        offset_y = (cell_h - thumb.height) // 2
        canvas.paste(thumb, (x + offset_x, y + offset_y))

        x += cell_w + margin
        if (idx + 1) % cols == 0:
            x = 0
            y += cell_h + margin

        if progress_callback is not None:
            progress_callback(int((idx + 1) / total * 100))

    # 确定输出路径
    if output_file is None:
        output_file = os.path.join(folder_path, "image_grid.png")

    # 创建父目录（如果不存在）
    out_dir = os.path.dirname(output_file)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    # 检查覆盖
    if not overwrite and os.path.exists(output_file):
        raise FileExistsError(f"输出文件已存在且未启用覆盖: {output_file}")

    # 根据扩展名选择格式和保存参数
    ext = os.path.splitext(output_file)[1].lower()
    format_map = {
        '.jpg': 'JPEG', '.jpeg': 'JPEG',
        '.png': 'PNG',
        '.gif': 'GIF',
        '.bmp': 'BMP',
        '.tiff': 'TIFF',
        '.webp': 'WEBP'
    }
    save_format = format_map.get(ext, 'PNG')
    save_kwargs = {'format': save_format}
    if save_format in ('JPEG', 'WEBP'):
        save_kwargs['quality'] = max(1, min(100, quality))
    if save_format == 'PNG':
        save_kwargs['optimize'] = True

    try:
        canvas.save(output_file, **save_kwargs)
    except Exception as e:
        raise OSError(f"保存文件失败: {e}")

    logger.info(f"网格已生成: {output_file}")
    return output_file


# ---------- 命令行入口 ----------
def main():
    parser = argparse.ArgumentParser(
        description="生成自适应缩略图网格（纯函数，无 GUI）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s /path/to/images --auto
  %(prog)s /path/to/images --width 1920 --height 1080 --orientation vertical
  %(prog)s /path/to/images --min-size 150 --margin 5 --output my_grid.jpg
  %(prog)s /path/to/images --auto --aspect-ratio 4:3 --bg-color '#222' --quality 90
        """
    )
    parser.add_argument("folder", nargs="?", help="图片文件夹路径")
    parser.add_argument("--width", type=int, default=None,
                        help="画布宽度 (px)，若不指定则使用默认值 1920")
    parser.add_argument("--height", type=int, default=None,
                        help="画布高度 (px)，若不指定则使用默认值 1080")
    parser.add_argument("--orientation", choices=["horizontal", "vertical"],
                        default=DEFAULT_ORIENTATION,
                        help="输出方向 (默认 horizontal)")
    parser.add_argument("--min-size", type=int, default=DEFAULT_MIN_CELL_SIZE,
                        help=f"最小格子尺寸 (px)，默认 {DEFAULT_MIN_CELL_SIZE}")
    parser.add_argument("--margin", type=int, default=DEFAULT_MARGIN,
                        help=f"格子间距 (px)，默认 {DEFAULT_MARGIN}")
    parser.add_argument("--bg-color", type=str, default=None,
                        help="背景颜色，支持 '#FFFFFF' 或 '255,255,255' 或颜色名 (默认白色)")
    parser.add_argument("--output", help="输出文件路径 (默认 folder/image_grid.png)")
    parser.add_argument("--auto", action="store_true",
                        help="自动计算最佳画布尺寸，忽略 --width/--height")
    parser.add_argument("--quality", type=int, default=DEFAULT_QUALITY,
                        help=f"JPEG/WEBP 质量 (1-100)，默认 {DEFAULT_QUALITY}")
    parser.add_argument("--aspect-ratio", type=str, default=f"{DEFAULT_ASPECT_RATIO[0]}:{DEFAULT_ASPECT_RATIO[1]}",
                        help="自动尺寸时的目标宽高比，格式 '宽:高' (默认 16:9)")
    parser.add_argument("--no-overwrite", action="store_true",
                        help="如果输出文件已存在则报错，不覆盖")
    parser.add_argument("--verbose", action="store_true",
                        help="显示详细进度信息")
    parser.add_argument("--quiet", action="store_true",
                        help="静默模式，只显示错误")
    parser.add_argument("--version", action="version",
                        version="%(prog)s 2.0.0")

    args = parser.parse_args()

    # 设置日志级别
    if args.quiet:
        logger.setLevel(logging.ERROR)
    elif args.verbose:
        logger.setLevel(logging.DEBUG)
    else:
        logger.setLevel(logging.INFO)

    # 获取文件夹路径
    if args.folder:
        folder = args.folder
    else:
        folder = input("请输入文件夹路径: ").strip()

    if not os.path.isdir(folder):
        logger.error(f"'{folder}' 不是有效目录")
        sys.exit(1)

    # 解析颜色
    bg_color = DEFAULT_BG_COLOR
    if args.bg_color:
        bg_color = parse_color(args.bg_color)

    # 解析宽高比
    aspect_ratio = DEFAULT_ASPECT_RATIO
    if args.aspect_ratio:
        try:
            aspect_ratio = parse_aspect_ratio(args.aspect_ratio)
        except ValueError as e:
            logger.error(f"宽高比解析失败: {e}")
            sys.exit(1)

    # 进度回调
    def progress_callback(pct):
        if args.verbose:
            sys.stdout.write(f"\r进度: {pct}%")
            sys.stdout.flush()
            if pct == 100:
                sys.stdout.write("\n")

    try:
        out = make_image_grid(
            folder_path=folder,
            output_width=args.width,
            output_height=args.height,
            orientation=args.orientation,
            min_cell_size=args.min_size,
            margin=args.margin,
            bg_color=bg_color,
            output_file=args.output,
            auto_size=args.auto,
            quality=args.quality,
            aspect_ratio=aspect_ratio,
            overwrite=not args.no_overwrite,
            progress_callback=progress_callback if args.verbose else None
        )
        print(f"缩略图网格已生成:\n{out}")
    except KeyboardInterrupt:
        print("\n用户中断", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        logger.error(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()