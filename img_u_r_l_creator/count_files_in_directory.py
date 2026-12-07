import os

def count_files_in_directory(directory):
    """
    Counts the number of files in a given directory.

    :param directory: The directory to count files in.
    :return: The count of files.
    """
    # List all entries in the directory
    all_entries = os.listdir(directory)
    
    # Filter out directories, counting only files
    file_count = sum(os.path.isfile(os.path.join(directory, entry)) for entry in all_entries)
    
    print(f"Number of files in directory '{directory}': {file_count}")
    return file_count