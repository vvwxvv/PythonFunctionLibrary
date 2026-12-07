import os
import shutil
import hashlib
from pathlib import Path
from typing import List, Set
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class ImageExtractor:
    """A class to extract images from folders and subfolders to a selected output directory."""

    def __init__(self):
        # Common image file extensions
        self.image_extensions = {
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".bmp",
            ".tiff",
            ".tif",
            ".webp",
            ".svg",
            ".ico",
            ".raw",
            ".cr2",
            ".nef",
            ".arw",
            ".dng",
            ".heic",
            ".heif",
            ".avif",
            ".jfif",
            ".pjpeg",
        }

        # Statistics tracking
        self.stats = {
            "total_found": 0,
            "total_copied": 0,
            "skipped_duplicates": 0,
            "errors": 0,
        }

    def is_image_file(self, file_path: str) -> bool:
        """Check if a file is an image based on its extension."""
        return Path(file_path).suffix.lower() in self.image_extensions

    def get_unique_filename(self, output_path: Path, filename: str) -> Path:
        """Generate a unique filename to avoid conflicts."""
        base_name = Path(filename).stem
        extension = Path(filename).suffix
        counter = 1
        new_path = output_path / filename

        while new_path.exists():
            new_filename = f"{base_name}_{counter}{extension}"
            new_path = output_path / new_filename
            counter += 1

        return new_path

    def calculate_file_hash(self, file_path: Path) -> str:
        """Calculate MD5 hash of a file to detect duplicates."""
        hash_md5 = hashlib.md5()
        try:
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_md5.update(chunk)
            return hash_md5.hexdigest()
        except Exception as e:
            logger.error(f"Error calculating hash for {file_path}: {str(e)}")
            return ""

    def extract_images_from_folder(
        self,
        source_folder: str,
        output_folder: str,
        organize_by_date: bool = False,
        create_subfolders: bool = True,
        preserve_structure: bool = False,
    ) -> dict:
        """
        Extract all images from a folder and its subfolders to an output directory.

        Args:
            source_folder (str): Path to the source folder containing images
            output_folder (str): Path to the output folder where images will be copied
            organize_by_date (bool): If True, organize images by creation date
            create_subfolders (bool): If True, create subfolders for organization
            preserve_structure (bool): If True, preserve the original folder structure

        Returns:
            dict: Statistics about the extraction process
        """
        # Reset statistics
        self.stats = {
            "total_found": 0,
            "total_copied": 0,
            "skipped_duplicates": 0,
            "errors": 0,
        }

        # Track file hashes to prevent duplicates
        self.copied_hashes: Set[str] = set()

        # Validate input paths
        source_path = Path(source_folder)
        output_path = Path(output_folder)

        if not source_path.exists():
            raise ValueError(f"Source folder does not exist: {source_folder}")

        if not source_path.is_dir():
            raise ValueError(f"Source path is not a directory: {source_folder}")

        # Create output directory if it doesn't exist
        output_path.mkdir(parents=True, exist_ok=True)

        logger.info(f"Starting image extraction from: {source_folder}")
        logger.info(f"Output directory: {output_folder}")

        # Find all image files recursively
        image_files = self._find_all_images(source_path)
        self.stats["total_found"] = len(image_files)

        logger.info(f"Found {len(image_files)} image files")

        # Process each image file
        for i, image_file in enumerate(image_files, 1):
            try:
                self._process_image_file(
                    image_file,
                    source_path,
                    output_path,
                    organize_by_date,
                    create_subfolders,
                    preserve_structure,
                )

                # Log progress every 10 files
                if i % 10 == 0:
                    logger.info(f"Processed {i}/{len(image_files)} files...")

            except Exception as e:
                logger.error(f"Error processing {image_file}: {str(e)}")
                self.stats["errors"] += 1

        # Log final statistics
        logger.info("Extraction completed!")
        logger.info(f"Total files found: {self.stats['total_found']}")
        logger.info(f"Total files copied: {self.stats['total_copied']}")
        logger.info(f"Skipped duplicates: {self.stats['skipped_duplicates']}")
        logger.info(f"Errors: {self.stats['errors']}")

        return self.stats

    def _find_all_images(self, source_path: Path) -> List[Path]:
        """Recursively find all image files in the source directory."""
        image_files = []

        # Walk through all subdirectories
        for root, dirs, files in os.walk(source_path):
            for file in files:
                file_path = Path(root) / file
                if self.is_image_file(str(file_path)):
                    image_files.append(file_path)

        return image_files

    def _process_image_file(
        self,
        image_file: Path,
        source_path: Path,
        output_path: Path,
        organize_by_date: bool,
        create_subfolders: bool,
        preserve_structure: bool,
    ):
        """Process a single image file and copy it to the output directory."""

        # Calculate file hash to check for content duplicates
        file_hash = self.calculate_file_hash(image_file)
        if not file_hash:
            logger.warning(f"Could not calculate hash for {image_file}, skipping...")
            self.stats["errors"] += 1
            return

        # Check if we already copied a file with the same content
        if file_hash in self.copied_hashes:
            logger.info(f"Skipping duplicate content: {image_file.name}")
            self.stats["skipped_duplicates"] += 1
            return

        # Determine the destination path
        if preserve_structure:
            # Preserve the original folder structure
            relative_path = image_file.relative_to(source_path)
            dest_path = output_path / relative_path
            dest_dir = dest_path.parent
        elif organize_by_date:
            # Organize by creation date
            creation_time = datetime.fromtimestamp(image_file.stat().st_ctime)
            date_folder = creation_time.strftime("%Y-%m-%d")
            dest_dir = output_path / date_folder
            dest_path = dest_dir / image_file.name
        elif create_subfolders:
            # Create subfolders based on file type
            file_extension = image_file.suffix.lower().lstrip(".")
            dest_dir = output_path / file_extension
            dest_path = dest_dir / image_file.name
        else:
            # Copy all to the main output directory
            dest_dir = output_path
            dest_path = dest_dir / image_file.name

        # Create destination directory if it doesn't exist
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Handle filename conflicts (same name but different content)
        if dest_path.exists():
            dest_path = self.get_unique_filename(dest_dir, image_file.name)

        # Copy the file
        try:
            shutil.copy2(image_file, dest_path)
            self.stats["total_copied"] += 1
            self.copied_hashes.add(file_hash)  # Track this hash as copied
            logger.debug(f"Copied: {image_file.name} -> {dest_path}")
        except Exception as e:
            logger.error(f"Failed to copy {image_file}: {str(e)}")
            self.stats["errors"] += 1
            raise


def extract_images_from_folder(
    source_folder: str,
    output_folder: str,
    organize_by_date: bool = False,
    create_subfolders: bool = True,
    preserve_structure: bool = False,
) -> dict:
    """
    Convenience function to extract images from a folder and its subfolders.

    Args:
        source_folder (str): Path to the source folder containing images
        output_folder (str): Path to the output folder where images will be copied
        organize_by_date (bool): If True, organize images by creation date
        create_subfolders (bool): If True, create subfolders for organization
        preserve_structure (bool): If True, preserve the original folder structure

    Returns:
        dict: Statistics about the extraction process

    Example:
        # Basic usage
        stats = extract_images_from_folder("C:/Photos", "C:/ExtractedImages")

        # Organize by date
        stats = extract_images_from_folder("C:/Photos", "C:/ExtractedImages", organize_by_date=True)

        # Organize by file type (creates jpg/, png/, etc. folders)
        stats = extract_images_from_folder("C:/Photos", "C:/ExtractedImages", create_subfolders=True)

        # Preserve original folder structure
        stats = extract_images_from_folder("C:/Photos", "C:/ExtractedImages", preserve_structure=True)
    """
    extractor = ImageExtractor()
    return extractor.extract_images_from_folder(
        source_folder,
        output_folder,
        organize_by_date,
        create_subfolders,
        preserve_structure,
    )


# Example usage and testing
if __name__ == "__main__":
    # Example usage
    try:
        # Replace these paths with your actual paths
        source_dir = "C:/Users/YourName/Pictures"
        output_dir = "C:/Users/YourName/ExtractedImages"

        print("Starting image extraction...")
        stats = extract_images_from_folder(
            source_folder=source_dir,
            output_folder=output_dir,
            organize_by_date=True,  # Organize by creation date
            create_subfolders=True,  # Create subfolders for different file types
            preserve_structure=False,  # Don't preserve original structure
        )

        print(f"\nExtraction completed!")
        print(f"Files found: {stats['total_found']}")
        print(f"Files copied: {stats['total_copied']}")
        print(f"Duplicates skipped: {stats['skipped_duplicates']}")
        print(f"Errors: {stats['errors']}")

    except Exception as e:
        print(f"Error: {str(e)}")
