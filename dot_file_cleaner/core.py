import os
from pathlib import Path
from typing import Optional, Callable

def remove_dotfiles(
    root_dir: str,
    recursive: bool = True,
    include_dot_dirs: bool = False,  # 是否也删除以点开头的目录（谨慎）
    progress_callback: Optional[Callable[[int], None]] = None,
) -> int:
    """
    删除指定目录下所有以点（.）开头的文件（及可选目录）。

    典型场景：清理从 Mac 复制到 Windows 时产生的 .DS_Store、._* 等隐藏文件。

    Args:
        root_dir: 要清理的根目录
        recursive: 是否递归处理子目录
        include_dot_dirs: 是否删除以点开头的目录（如 .git, .vscode），默认 False（安全）
        progress_callback: 进度回调，传入已删除文件数

    Returns:
        成功删除的文件/目录数量
    """
    root = Path(root_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"'{root_dir}' is not a valid directory.")

    deleted = 0

    # 构建遍历器
    if recursive:
        iterator = root.rglob('*')
    else:
        iterator = root.glob('*')

    # 为了避免在遍历过程中删除目录导致迭代器出错，先收集所有需要删除的条目
    to_delete = []
    for item in iterator:
        # 如果是文件且以点开头
        if item.is_file() and item.name.startswith('.'):
            to_delete.append(item)
        # 如果是目录且以点开头，且允许删除目录
        elif include_dot_dirs and item.is_dir() and item.name.startswith('.'):
            to_delete.append(item)

    total = len(to_delete)
    for idx, item in enumerate(to_delete, 1):
        try:
            if item.is_dir():
                import shutil
                shutil.rmtree(item)  # 删除目录及其所有内容
            else:
                item.unlink()       # 删除文件
            deleted += 1
        except Exception as e:
            print(f"Failed to delete {item}: {e}")

        if progress_callback:
            progress_callback(idx)   # 传递当前进度（可以改为 deleted 或百分比）

    return deleted


# ========== 示例用法 ==========
if __name__ == "__main__":
    # 删除当前目录及其子目录下所有点文件（不删除隐藏目录）
    count = remove_dotfiles(".", recursive=True)
    print(f"Deleted {count} dot files.")

    # 如果想同时删除 .git 等隐藏目录（请谨慎！）
    # count = remove_dotfiles(".", recursive=True, include_dot_dirs=True)