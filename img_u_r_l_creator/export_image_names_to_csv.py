import os
import csv
import re
import logging
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox


class ImageFormat(Enum):
    """Supported image formats."""

    JPG = ".jpg"
    JPEG = ".jpeg"
    PNG = ".png"
    GIF = ".gif"
    BMP = ".bmp"
    TIFF = ".tiff"
    WEBP = ".webp"


@dataclass
class ImageRecord:
    """Data class for image record."""

    img_url: str
    tag_en: str
    order: str
    year: str

    def to_dict(self) -> Dict[str, str]:
        """Convert to dictionary for CSV writing."""
        return {
            "img_url": self.img_url,
            "tag_en": self.tag_en,
            "order": self.order,
            "year": self.year,
        }


class ImageCsvExporterError(Exception):
    """Custom exception for ImageCsvExporter."""

    pass


def generate_timestamped_filename(base_name: str = "image_export") -> str:
    """
    Generate a timestamped CSV filename.

    Args:
        base_name: Base name for the CSV file

    Returns:
        Timestamped filename in format: base_name_day_month_year_hour_min.csv
    """
    now = datetime.now()
    timestamp = now.strftime("%d_%m_%Y_%H_%M")
    return f"{base_name}_{timestamp}.csv"


def select_output_folder() -> Optional[str]:
    """
    Open a folder dialog to select output directory.

    Returns:
        Selected folder path or None if cancelled
    """
    # Hide the main tkinter window
    root = tk.Tk()
    root.withdraw()

    try:
        folder_path = filedialog.askdirectory(
            title="Select Output Folder for CSV File", initialdir=os.getcwd()
        )
        return folder_path if folder_path else None
    except Exception as e:
        messagebox.showerror("Error", f"Error selecting folder: {e}")
        return None
    finally:
        root.destroy()


def create_output_path(output_folder: str, filename: str) -> str:
    """
    Create full output path for CSV file.

    Args:
        output_folder: Output folder path
        filename: CSV filename

    Returns:
        Full path to output CSV file
    """
    return os.path.join(output_folder, filename)


class ImageCsvExporter:
    """
    Production-level image CSV exporter with comprehensive error handling,
    logging, and configuration management.
    """

    def __init__(
        self,
        url_prefix: str = "",
        supported_formats: Optional[List[ImageFormat]] = None,
        log_level: int = logging.INFO,
    ):
        """
        Initialize the ImageCsvExporter.

        Args:
            url_prefix: URL prefix to prepend to image filenames
            supported_formats: List of supported image formats
            log_level: Logging level
        """
        self.url_prefix = url_prefix.rstrip("/")
        if self.url_prefix and not self.url_prefix.endswith("/"):
            self.url_prefix += "/"

        self.supported_formats = supported_formats or list(ImageFormat)
        self.image_extensions = tuple(fmt.value for fmt in self.supported_formats)

        self._setup_logging(log_level)

    def _setup_logging(self, log_level: int) -> None:
        """Setup logging configuration."""
        self.logger = logging.getLogger(self.__class__.__name__)
        self.logger.setLevel(log_level)

        if not self.logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            )
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)

    def _validate_folder_path(self, folder_path: str) -> Path:
        """
        Validate and return Path object for folder.

        Args:
            folder_path: Path to the folder containing images

        Returns:
            Path object

        Raises:
            ImageCsvExporterError: If folder doesn't exist or isn't accessible
        """
        path = Path(folder_path)

        if not path.exists():
            raise ImageCsvExporterError(f"Folder does not exist: {folder_path}")

        if not path.is_dir():
            raise ImageCsvExporterError(f"Path is not a directory: {folder_path}")

        if not os.access(path, os.R_OK):
            raise ImageCsvExporterError(f"No read permission for folder: {folder_path}")

        return path

    def _validate_output_path(self, output_path: str) -> Path:
        """
        Validate output CSV path.

        Args:
            output_path: Path for output CSV file

        Returns:
            Path object

        Raises:
            ImageCsvExporterError: If output path is invalid
        """
        path = Path(output_path)

        # Check if parent directory exists and is writable
        parent_dir = path.parent
        if not parent_dir.exists():
            raise ImageCsvExporterError(
                f"Output directory does not exist: {parent_dir}"
            )

        if not os.access(parent_dir, os.W_OK):
            raise ImageCsvExporterError(
                f"No write permission for directory: {parent_dir}"
            )

        return path

    def _get_image_files(self, folder_path: Path) -> List[Tuple[str, str]]:
        """
        Get all image files from the folder and all subfolders recursively.

        Args:
            folder_path: Path object for the folder

        Returns:
            List of tuples (filename, relative_path)
        """
        try:
            image_files = []

            # Walk through all subdirectories recursively
            for file_path in folder_path.rglob("*"):
                if file_path.is_file() and file_path.name.lower().endswith(
                    self.image_extensions
                ):
                    # Get relative path from the root folder
                    relative_path = str(file_path.relative_to(folder_path))
                    image_files.append((file_path.name, relative_path))

            # Sort by relative path for consistent ordering
            image_files.sort(key=lambda x: x[1])

            self.logger.info(
                f"Found {len(image_files)} image files in {folder_path} and subfolders"
            )
            return image_files

        except PermissionError as e:
            raise ImageCsvExporterError(f"Permission denied accessing folder: {e}")
        except Exception as e:
            raise ImageCsvExporterError(f"Error reading folder contents: {e}")

    def _parse_filename(self, filename: str) -> Tuple[str, str, str]:
        """
        Parse filename to extract tag, order, and year.

        Args:
            filename: Image filename

        Returns:
            Tuple of (tag_en, order, year)
        """
        # Remove extension
        name_no_ext = os.path.splitext(filename)[0]

        # Extract order (number after last underscore)
        order_match = re.search(r"_(\d+)$", name_no_ext)
        if order_match:
            # Remove leading zeros from order number
            order = str(int(order_match.group(1)))
        else:
            order = ""

        # Extract tag_en (remove trailing _number, replace _ with space, title case)
        tag_part = re.sub(r"_\d+$", "", name_no_ext)

        # Check if filename starts with a 4-digit year (e.g., 2017_xxx_xxxx)
        year_match = re.match(r"^(\d{4})_", tag_part)
        if year_match:
            year = year_match.group(1)
            # Remove year from tag_part and clean up
            tag_part = re.sub(r"^\d{4}_", "", tag_part)
        else:
            year = ""

        tag_en = tag_part.replace("_", " ").title()

        return tag_en, order, year

    def _create_image_record(self, filename: str, relative_path: str) -> ImageRecord:
        """
        Create ImageRecord from filename and relative path.

        Args:
            filename: Image filename
            relative_path: Relative path from root folder

        Returns:
            ImageRecord object
        """
        tag_en, order, year = self._parse_filename(filename)
        img_url = f"{self.url_prefix}{relative_path}"

        return ImageRecord(
            img_url=img_url,
            tag_en=tag_en,
            order=order,
            year=year,
        )

    def export_to_csv(
        self, folder_path: str, output_csv: str, url_prefix: Optional[str] = None
    ) -> int:
        """
        Export image names to CSV file.

        Args:
            folder_path: Path to folder containing images
            output_csv: Path for output CSV file
            url_prefix: Optional URL prefix (overrides instance default)

        Returns:
            Number of images exported

        Raises:
            ImageCsvExporterError: If operation fails
        """
        try:
            # Use provided URL prefix or instance default
            if url_prefix is not None:
                original_prefix = self.url_prefix
                self.url_prefix = url_prefix.rstrip("/")
                if self.url_prefix and not self.url_prefix.endswith("/"):
                    self.url_prefix += "/"

            # Validate paths
            folder_path_obj = self._validate_folder_path(folder_path)
            output_path_obj = self._validate_output_path(output_csv)

            # Get image files
            image_files = self._get_image_files(folder_path_obj)

            if not image_files:
                self.logger.warning(f"No image files found in {folder_path}")
                return 0

            # Create image records
            records = []
            for filename, relative_path in image_files:
                try:
                    record = self._create_image_record(filename, relative_path)
                    records.append(record)
                except Exception as e:
                    self.logger.error(f"Error processing file {relative_path}: {e}")
                    continue

            # Write to CSV
            self._write_csv(output_path_obj, records)

            self.logger.info(
                f"Successfully exported {len(records)} images to {output_csv}"
            )
            return len(records)

        except ImageCsvExporterError:
            raise
        except Exception as e:
            raise ImageCsvExporterError(f"Unexpected error during export: {e}")
        finally:
            # Restore original URL prefix if it was temporarily changed
            if url_prefix is not None:
                self.url_prefix = original_prefix

    def _write_csv(self, output_path: Path, records: List[ImageRecord]) -> None:
        """
        Write image records to CSV file.

        Args:
            output_path: Path for output CSV file
            records: List of ImageRecord objects

        Raises:
            ImageCsvExporterError: If writing fails
        """
        try:
            with open(output_path, "w", newline="", encoding="utf-8") as csvfile:
                fieldnames = ["img_url", "tag_en", "order", "year"]
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)

                writer.writeheader()
                for record in records:
                    writer.writerow(record.to_dict())

        except IOError as e:
            raise ImageCsvExporterError(f"Error writing to CSV file: {e}")

    def get_supported_formats(self) -> List[str]:
        """Get list of supported image formats."""
        return [fmt.value for fmt in self.supported_formats]

    def add_supported_format(self, extension: str) -> None:
        """
        Add a new supported image format.

        Args:
            extension: File extension (e.g., '.svg')
        """
        if not extension.startswith("."):
            extension = f".{extension}"

        # Create a new ImageFormat enum member (for demonstration)
        # In production, you might want to use a different approach
        self.image_extensions = self.image_extensions + (extension.lower(),)
        self.logger.info(f"Added support for {extension} format")

    def export_to_csv_with_folder_selection(
        self,
        folder_path: str,
        base_filename: str = "image_export",
        url_prefix: Optional[str] = None,
    ) -> Tuple[int, Optional[str]]:
        """
        Export image names to CSV with folder selection dialog and timestamped filename.

        Args:
            folder_path: Path to folder containing images
            base_filename: Base name for the CSV file (without extension)
            url_prefix: Optional URL prefix (overrides instance default)

        Returns:
            Tuple of (number of images exported, output file path or None if cancelled)

        Raises:
            ImageCsvExporterError: If operation fails
        """
        try:
            # Select output folder
            output_folder = select_output_folder()
            if output_folder is None:
                self.logger.info("Output folder selection cancelled by user")
                return 0, None

            # Generate timestamped filename
            timestamped_filename = generate_timestamped_filename(base_filename)

            # Create full output path
            output_csv = create_output_path(output_folder, timestamped_filename)

            # Export using the existing method
            count = self.export_to_csv(folder_path, output_csv, url_prefix)

            self.logger.info(f"CSV saved to: {output_csv}")
            return count, output_csv

        except ImageCsvExporterError:
            raise
        except Exception as e:
            raise ImageCsvExporterError(
                f"Unexpected error during export with folder selection: {e}"
            )


def export_image_names_to_csv(
    folder_path: str, output_csv: str, url_prefix: str = ""
) -> int:
    """
    Convenience function to export image names to CSV.

    Args:
        folder_path: Path to folder containing images
        output_csv: Path for output CSV file
        url_prefix: URL prefix to prepend to image filenames

    Returns:
        Number of images exported

    Raises:
        ImageCsvExporterError: If operation fails
    """
    exporter = ImageCsvExporter(url_prefix=url_prefix)
    return exporter.export_to_csv(folder_path, output_csv)


def export_image_names_to_csv_with_folder_selection(
    folder_path: str, base_filename: str = "image_export", url_prefix: str = ""
) -> Tuple[int, Optional[str]]:
    """
    Convenience function to export image names to CSV with folder selection and timestamped filename.

    Args:
        folder_path: Path to folder containing images
        base_filename: Base name for the CSV file (without extension)
        url_prefix: URL prefix to prepend to image filenames

    Returns:
        Tuple of (number of images exported, output file path or None if cancelled)

    Raises:
        ImageCsvExporterError: If operation fails
    """
    exporter = ImageCsvExporter(url_prefix=url_prefix)
    return exporter.export_to_csv_with_folder_selection(
        folder_path, base_filename, url_prefix
    )


# Example usage:
"""
# Basic usage with folder selection and timestamped filename
exporter = ImageCsvExporter()
count, output_path = exporter.export_to_csv_with_folder_selection(
    folder_path="path/to/images",
    base_filename="my_images"
)
# Output: my_images_15_12_2024_14_30.csv

# Using the convenience function
count, output_path = export_image_names_to_csv_with_folder_selection(
    folder_path="path/to/images",
    base_filename="exported_images"
)

# CLI usage with folder selection
python export_image_names_to_csv.py "path/to/images" --select-folder --base-filename "my_export"

# CLI usage with custom output path
python export_image_names_to_csv.py "path/to/images" --output-csv "output.csv"
"""


# Example usage and CLI interface
def main():
    """Example usage of the ImageCsvExporter class."""
    import argparse

    parser = argparse.ArgumentParser(description="Export image names to CSV")
    parser.add_argument("folder_path", help="Path to folder containing images")
    parser.add_argument(
        "--output-csv", help="Output CSV file path (optional if using --select-folder)"
    )
    parser.add_argument("--url-prefix", default="", help="URL prefix for images")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )
    parser.add_argument(
        "--select-folder",
        action="store_true",
        help="Use folder selection dialog for output location",
    )
    parser.add_argument(
        "--base-filename",
        default="image_export",
        help="Base filename for timestamped CSV (used with --select-folder)",
    )

    args = parser.parse_args()

    # Setup logging level
    log_level = getattr(logging, args.log_level.upper())

    try:
        # Create exporter instance
        exporter = ImageCsvExporter(url_prefix=args.url_prefix, log_level=log_level)

        if args.select_folder:
            # Use folder selection and timestamped filename
            count, output_path = exporter.export_to_csv_with_folder_selection(
                args.folder_path, args.base_filename
            )
            if output_path:
                print(f"Successfully exported {count} images to {output_path}")
            else:
                print("Export cancelled by user")
        else:
            # Use traditional method with specified output path
            if not args.output_csv:
                print("Error: --output-csv is required when not using --select-folder")
                return 1

            count = exporter.export_to_csv(args.folder_path, args.output_csv)
            print(f"Successfully exported {count} images to {args.output_csv}")

    except ImageCsvExporterError as e:
        print(f"Error: {e}")
        return 1
    except KeyboardInterrupt:
        print("\nOperation cancelled by user")
        return 1
    except Exception as e:
        print(f"Unexpected error: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit(main())
