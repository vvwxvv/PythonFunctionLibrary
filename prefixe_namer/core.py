import os


def rename_files_in_all_subfolders(root_directory):
    """
    Recursively walk through all directories and subdirectories,
    renaming files to match their immediate parent folder name.
    """
    for dirpath, dirnames, filenames in os.walk(root_directory):
        folder_name = os.path.basename(dirpath)
        files = [f for f in filenames if os.path.isfile(os.path.join(dirpath, f))]

        for i, filename in enumerate(sorted(files), start=1):
            old_path = os.path.join(dirpath, filename)
            file_extension = os.path.splitext(filename)[1]
            new_filename = f"{folder_name}_{i:03d}{file_extension}"
            new_path = os.path.join(dirpath, new_filename)

            try:
                os.rename(old_path, new_path)
                print(f"Renamed {filename} to {new_filename} in {dirpath}")
            except OSError as e:
                print(f"Error renaming {filename} in {dirpath}: {e}")


def rename_files_with_custom_prefix(folder_path, prefix):
    """Renames all files in the specified folder to have a prefix followed by a sequential number."""
    try:
        files = [
            f
            for f in os.listdir(folder_path)
            if os.path.isfile(os.path.join(folder_path, f))
        ]
        files.sort()

        for i, filename in enumerate(files):
            new_filename = f"{prefix}_{i+1}{os.path.splitext(filename)[1]}"
            old_file_path = os.path.join(folder_path, filename)
            new_file_path = os.path.join(folder_path, new_filename)

            os.rename(old_file_path, new_file_path)
            print(f"Renamed {filename} to {new_filename}")
    except OSError as e:
        print(f"Error: {e}")
