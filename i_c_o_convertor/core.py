import os
import logging
from typing import List, Optional, Callable, Union
from pathlib import Path
from PIL import Image
from dataclasses import dataclass


@dataclass
class ConversionStats:
    """Statistics for conversion process."""

    total_files: int = 0
    processed_files: int = 0
    failed_files: int = 0
    skipped_files: int = 0
    errors: List[str] = None

    def __post_init__(self):
        if self.errors is None:
            self.errors = []


@dataclass
class ConversionConfig:
    """Configuration for ICO conversion."""

    ico_sizes: List[int] = None
    preserve_originals: bool = False
    recursive: bool = True

    def __post_init__(self):
        if self.ico_sizes is None:
            self.ico_sizes = [16, 32, 48, 64, 128, 256]


class ImageConverterError(Exception):
    """Custom exception for image conversion errors."""

    pass


class ImageToIcoConverter:
    """
    ICO format converter for batch processing images to ICO format.

    Features:
    - Batch processing with progress tracking
    - Comprehensive error handling
    - Logging support
    - Configurable ICO sizes
    - Multiple ICO sizes support
    """

    SUPPORTED_INPUT_FORMATS = {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".tiff",
        ".tif",
        ".bmp",
    }

    def __init__(
        self, config: ConversionConfig, logger: Optional[logging.Logger] = None
    ):
        """
        Initialize the converter.

        Args:
            config: Conversion configuration
            logger: Optional logger instance
        """
        self.config = config
        self.logger = logger or self._setup_logger()
        self._validate_config()

    def _setup_logger(self) -> logging.Logger:
        """Setup default logger."""
        logger = logging.getLogger(__name__)
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
        return logger

    def _validate_config(self) -> None:
        """Validate configuration parameters."""
        if self.config.ico_sizes:
            invalid_sizes = [
                size for size in self.config.ico_sizes if not (1 <= size <= 256)
            ]
            if invalid_sizes:
                raise ImageConverterError(
                    f"Invalid ICO sizes: {invalid_sizes}. Must be between 1-256."
                )

    def convert_batch(
        self,
        source_folder: Union[str, Path],
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> ConversionStats:
        """
        Convert all supported images in a folder to ICO format.

        Args:
            source_folder: Path to source folder
            progress_callback: Optional callback for progress updates (0-100)

        Returns:
            ConversionStats: Statistics about the conversion process
        """
        source_path = Path(source_folder)
        if not source_path.exists():
            raise ImageConverterError(f"Source folder does not exist: {source_folder}")

        stats = ConversionStats()

        # Find all supported image files
        image_files = self._find_image_files(source_path)
        stats.total_files = len(image_files)

        if stats.total_files == 0:
            self.logger.warning("No supported image files found.")
            if progress_callback:
                progress_callback(100)
            return stats

        self.logger.info(f"Found {stats.total_files} image files to process.")

        # Process each file
        for i, file_path in enumerate(image_files):
            try:
                success = self._convert_single_file(file_path)
                if success:
                    stats.processed_files += 1
                else:
                    stats.skipped_files += 1

            except Exception as e:
                error_msg = f"Failed to process {file_path}: {str(e)}"
                self.logger.error(error_msg)
                stats.errors.append(error_msg)
                stats.failed_files += 1

            # Update progress
            if progress_callback:
                progress = int(((i + 1) / stats.total_files) * 100)
                progress_callback(progress)

        self._log_stats(stats)
        return stats

    def convert_single(
        self,
        input_path: Union[str, Path],
        output_path: Optional[Union[str, Path]] = None,
    ) -> bool:
        """
        Convert a single image file to ICO format.

        Args:
            input_path: Path to input image
            output_path: Optional output path (auto-generated if None)

        Returns:
            bool: True if successful, False otherwise
        """
        input_path = Path(input_path)
        if not input_path.exists():
            raise ImageConverterError(f"Input file does not exist: {input_path}")

        if output_path is None:
            output_path = input_path.with_suffix(".ico")
        else:
            output_path = Path(output_path)

        return self._convert_single_file(input_path, output_path)

    def _find_image_files(self, source_path: Path) -> List[Path]:
        """Find all supported image files in the source directory."""
        image_files = []

        if self.config.recursive:
            pattern = "**/*"
        else:
            pattern = "*"

        for file_path in source_path.glob(pattern):
            if (
                file_path.is_file()
                and file_path.suffix.lower() in self.SUPPORTED_INPUT_FORMATS
            ):
                image_files.append(file_path)

        return sorted(image_files)

    def _convert_single_file(
        self, input_path: Path, output_path: Optional[Path] = None
    ) -> bool:
        """Convert a single image file to ICO format."""
        if output_path is None:
            output_path = input_path.with_suffix(".ico")

        try:
            with Image.open(input_path) as img:
                self.logger.info(f"Processing: {input_path.name}")

                # Convert to ICO
                self._convert_to_ico(img, output_path)

                # Remove original if not preserving and different from output
                if not self.config.preserve_originals and input_path != output_path:
                    input_path.unlink()
                    self.logger.info(f"Removed original: {input_path.name}")

                return True

        except Exception as e:
            self.logger.error(f"Error processing {input_path.name}: {str(e)}")
            return False

    def _convert_to_ico(self, img: Image.Image, output_path: Path) -> None:
        """Convert image to ICO format with multiple sizes."""
        # Validate and filter sizes
        valid_sizes = [size for size in self.config.ico_sizes if 1 <= size <= 256]
        if not valid_sizes:
            valid_sizes = [32]
            self.logger.warning("No valid ICO sizes provided, using default 32x32")

        # Convert to RGBA for transparency support
        if img.mode != "RGBA":
            img = img.convert("RGBA")

        # Create resized images for each size
        resized_images = []
        for size in valid_sizes:
            resized_img = img.resize((size, size), Image.Resampling.LANCZOS)
            resized_images.append(resized_img)

        # Save as ICO
        try:
            if len(resized_images) == 1:
                resized_images[0].save(output_path, format="ICO")
            else:
                resized_images[0].save(
                    output_path,
                    format="ICO",
                    sizes=[(size, size) for size in valid_sizes],
                    append_images=resized_images[1:],
                )

            file_size_kb = output_path.stat().st_size / 1024
            self.logger.info(
                f"Created ICO: {output_path.name} ({file_size_kb:.2f} KB) "
                f"with sizes: {valid_sizes}"
            )

        except Exception as e:
            # Fallback to single size
            self.logger.warning(f"Multi-size ICO failed, trying single size: {e}")
            resized_images[0].save(output_path, format="ICO")
            self.logger.info(f"Created single-size ICO: {output_path.name}")

    def _log_stats(self, stats: ConversionStats) -> None:
        """Log conversion statistics."""
        self.logger.info("=== Conversion Complete ===")
        self.logger.info(f"Total files: {stats.total_files}")
        self.logger.info(f"Processed: {stats.processed_files}")
        self.logger.info(f"Failed: {stats.failed_files}")
        self.logger.info(f"Skipped: {stats.skipped_files}")

        if stats.errors:
            self.logger.warning(f"Errors encountered: {len(stats.errors)}")
            for error in stats.errors[:5]:  # Show first 5 errors
                self.logger.warning(f"  - {error}")


def ConvertImgOptimize(
    source_folder: str,
    progress_callback=None,
    ico_sizes: Optional[List[int]] = None,
):
    """
    Wrapper function to match the interface expected by main.py

    Args:
        source_folder: Path to source folder
        progress_callback: Optional callback for progress updates
        ico_sizes: List of ICO sizes
    """
    # Create configuration
    config = ConversionConfig(
        ico_sizes=ico_sizes,
        preserve_originals=False,
        recursive=True,
    )

    # Create converter instance
    converter = ImageToIcoConverter(config)

    # Convert batch
    stats = converter.convert_batch(
        source_folder=source_folder,
        progress_callback=progress_callback,
    )

    return stats


# Example usage
if __name__ == "__main__":
    # Configure the converter
    config = ConversionConfig(
        ico_sizes=[16, 32, 48, 64, 128, 256],
        preserve_originals=False,
        recursive=True,
    )

    # Create converter instance
    converter = ImageToIcoConverter(config)

    # Convert all images in a folder
    def progress_callback(percent):
        print(f"Progress: {percent}%")

    try:
        stats = converter.convert_batch(
            source_folder="./images", progress_callback=progress_callback
        )
        print(f"Conversion completed. Processed {stats.processed_files} files.")

    except ImageConverterError as e:
        print(f"Conversion error: {e}")
