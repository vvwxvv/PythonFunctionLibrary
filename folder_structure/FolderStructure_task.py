#!/usr/bin/env python3
"""
folder_structure_main.py — 一键生成文件夹结构的 Markdown 树。

使用 folder_to_md.py 中的 MarkdownTreeGenerator，自动排除常见文件夹，
输出文件自动命名为 "<项目名>_file_structure.md"，并保存到用户指定的输出目录
（若未指定，则保存在项目目录下）。
"""

import sys
import traceback
from pathlib import Path


# 从 folder_to_md.py 导入核心类
from src.assets.folder_to_md import MarkdownTreeGenerator, TreeConfig


def resolve_config(relative_path: str) -> str:
    """PyInstaller 及开发环境路径解析"""
    if hasattr(sys, '_MEIPASS'):
        base_path = Path(sys._MEIPASS)
    else:
        base_path = Path(__file__).parent
    return str(base_path / relative_path)


def generate_task(project_dir: str, output_dir: str, progress_callback=None) -> str:
    """
    任务函数：生成 Markdown 结构文件。
    """
    project_path = Path(project_dir)
    if not project_path.is_dir():
        return f"'{project_path}' is not a valid folder."

    # 确定输出目录（用户未选择时使用项目目录）
    out_dir = Path(output_dir) if output_dir.strip() else project_path
    out_dir.mkdir(parents=True, exist_ok=True)

    # 构造配置（采用默认排除规则，自动命名输出文件）
    config = TreeConfig(
        root_dir=project_path,
        output_dir=out_dir,          # 仅指定目录，文件名自动生成
        output_file=None,            # 设置为 None 意味着不覆盖，但实际我们让 output_dir 生效
        verbose=False,               # 避免在控制台输出过多，由 UI 负责进度
    )
    # 注意：TreeConfig 内部会处理 output_file 为 _AUTO_OUTPUT，所以 output_dir 有效。

    generator = MarkdownTreeGenerator(config, logger=None)  # 无日志输出，由 UI 控制

    try:
        # 由于原 .run() 会输出日志到控制台，我们可以在调用前暂时抑制，但这里我们直接调用
        # 并捕获结果
        result = generator.run()
        # 但 .run() 会打印到控制台，我们更希望只获得结果。
        # 我们可以调用 .generate() 获取内容，然后手动写入文件。
        # 但为了保持一致性，我们使用 .run()，但重定向日志？为了简洁，我们直接调用 .generate()
        # 手动写入，同时模拟进度（文件数未知，无法精准，我们仅在前后报告）。
        if progress_callback:
            progress_callback(0)

        # 生成 Markdown 内容
        markdown = generator.generate()

        # 写入文件（沿用原 auto 命名逻辑）
        output_path = out_dir / derive_default_output_name(project_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(markdown, encoding="utf-8")

        if progress_callback:
            progress_callback(100)

        # 构造返回信息
        stats = generator.stats
        result_msg = (
            f"Structure generated successfully!\n"
            f"Output: {output_path.resolve()}\n"
            f"Folders: {stats.folders}\n"
            f"Files: {stats.files}\n"
            f"Excluded: {stats.excluded_dirs + stats.excluded_files} items\n"
            f"Permission errors: {stats.permission_errors}"
        )
        return result_msg

    except Exception as e:
        return f"❌ Generation failed: {str(e)}"


# 辅助函数：复制自 folder_to_md.py（或直接导入）
def derive_default_output_name(root_dir: Path | str) -> str:
    """从项目文件夹名生成默认输出文件名。"""
    from src.assets.folder_to_md import derive_default_output_name as _derive
    return _derive(root_dir)


