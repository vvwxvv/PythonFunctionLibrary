import os
import json
import fitz  # PyMuPDF
from pathlib import Path
import logging
from typing import Optional, Dict, List, Any
from dataclasses import dataclass, asdict
from enum import Enum
import time


class TextFormat(Enum):
    """Supported text export formats."""

    JSON = "json"
    TXT = "txt"

    def __str__(self):
        return self.value


@dataclass
class TextExtractionConfig:
    """Configuration for PDF text extraction."""

    preserve_layout: bool = True
    include_page_numbers: bool = True
    include_row_numbers: bool = True
    min_text_length: int = 1
    remove_empty_pages: bool = False
    text_format: TextFormat = TextFormat.JSON

    def __post_init__(self):
        """Validate configuration parameters."""
        if self.min_text_length < 0:
            raise ValueError("min_text_length must be non-negative")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "preserve_layout": self.preserve_layout,
            "include_page_numbers": self.include_page_numbers,
            "include_row_numbers": self.include_row_numbers,
            "min_text_length": self.min_text_length,
            "remove_empty_pages": self.remove_empty_pages,
            "text_format": str(self.text_format),
        }


@dataclass
class PageText:
    """Text content from a single page."""

    page_number: int
    rows: List[str]
    total_rows: int
    has_content: bool

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "page_number": self.page_number,
            "rows": self.rows,
            "total_rows": self.total_rows,
            "has_content": self.has_content,
        }


@dataclass
class ExtractionStats:
    """Statistics from PDF text extraction."""

    total_pages: int = 0
    pages_with_content: int = 0
    total_rows: int = 0
    processing_time: float = 0.0
    output_file: Optional[Path] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_pages": self.total_pages,
            "pages_with_content": self.pages_with_content,
            "total_rows": self.total_rows,
            "processing_time": self.processing_time,
            "output_file": str(self.output_file) if self.output_file else None,
        }


class PDFTextExtractorError(Exception):
    """Base exception for PDF text extraction errors."""

    pass


class PDFTextExtractor:
    """
    Production-level PDF text extractor with comprehensive error handling,
    logging, and configurable extraction settings.
    """

    def __init__(
        self,
        config: Optional[TextExtractionConfig] = None,
        logger: Optional[logging.Logger] = None,
    ):
        """
        Initialize the PDF text extractor.

        Args:
            config: Configuration object for extraction settings
            logger: Optional logger instance
        """
        self.config = config or TextExtractionConfig()
        self.logger = logger or self._setup_logger()
        self._stats = ExtractionStats()
        self._extracted_pages: List[PageText] = []

    def _setup_logger(self) -> logging.Logger:
        """Set up default logger if none provided."""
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

    def extract_text(
        self, pdf_path: str | Path, output_path: Optional[str | Path] = None
    ) -> ExtractionStats:
        """
        Extract text from a PDF file and export to JSON.

        Args:
            pdf_path: Path to the PDF file
            output_path: Path for output file (optional, auto-generated if not provided)

        Returns:
            ExtractionStats object with processing statistics

        Raises:
            PDFTextExtractorError: If extraction fails
        """
        start_time = time.time()
        pdf_path = Path(pdf_path)

        # Reset statistics and data
        self._stats = ExtractionStats()
        self._extracted_pages.clear()

        try:
            self._validate_inputs(pdf_path)

            # Generate output path if not provided
            if output_path is None:
                output_path = pdf_path.parent / f"{pdf_path.stem}_extracted_text.json"
            else:
                output_path = Path(output_path)

            # Ensure output directory exists
            output_path.parent.mkdir(parents=True, exist_ok=True)

            self._stats.output_file = output_path

            with fitz.open(str(pdf_path)) as pdf_document:
                self._stats.total_pages = len(pdf_document)
                self.logger.info(f"Processing PDF with {self._stats.total_pages} pages")

                for page_num in range(len(pdf_document)):
                    try:
                        page_text = self._extract_page_text(pdf_document, page_num)
                        if page_text.has_content or not self.config.remove_empty_pages:
                            self._extracted_pages.append(page_text)
                            if page_text.has_content:
                                self._stats.pages_with_content += 1
                                self._stats.total_rows += page_text.total_rows
                    except Exception as e:
                        self.logger.error(f"Error processing page {page_num + 1}: {e}")
                        # Add empty page for consistency
                        empty_page = PageText(
                            page_number=page_num + 1,
                            rows=[],
                            total_rows=0,
                            has_content=False,
                        )
                        self._extracted_pages.append(empty_page)

                # Export to JSON
                self._export_to_json(output_path)

        except Exception as e:
            raise PDFTextExtractorError(f"Failed to extract text: {e}") from e
        finally:
            self._stats.processing_time = time.time() - start_time
            self._log_completion_stats()

        return self._stats

    def _validate_inputs(self, pdf_path: Path) -> None:
        """Validate input parameters."""
        if not pdf_path.exists():
            raise PDFTextExtractorError(f"PDF file not found: {pdf_path}")
        if not pdf_path.is_file():
            raise PDFTextExtractorError(f"Path is not a file: {pdf_path}")
        if pdf_path.suffix.lower() != ".pdf":
            raise PDFTextExtractorError(f"File is not a PDF: {pdf_path}")

    def _extract_page_text(
        self, pdf_document: fitz.Document, page_num: int
    ) -> PageText:
        """Extract text from a single page."""
        page = pdf_document.load_page(page_num)

        if self.config.preserve_layout:
            # Extract text with layout preservation
            text_dict = page.get_text("dict")
            rows = self._extract_rows_from_dict(text_dict)
        else:
            # Extract plain text and split into rows
            text = page.get_text()
            rows = [line.strip() for line in text.split("\n") if line.strip()]

        # Filter rows by minimum length
        filtered_rows = [
            row for row in rows if len(row.strip()) >= self.config.min_text_length
        ]

        has_content = len(filtered_rows) > 0

        return PageText(
            page_number=page_num + 1,
            rows=filtered_rows,
            total_rows=len(filtered_rows),
            has_content=has_content,
        )

    def _extract_rows_from_dict(self, text_dict: Dict[str, Any]) -> List[str]:
        """Extract rows from PyMuPDF text dictionary with layout preservation."""
        rows = []

        if "blocks" not in text_dict:
            return rows

        # Group text by vertical position (y-coordinate) to identify rows
        text_elements = []

        for block in text_dict["blocks"]:
            if "lines" in block:
                for line in block["lines"]:
                    for span in line["spans"]:
                        text_elements.append(
                            {
                                "text": span["text"],
                                "y": span["bbox"][1],  # y-coordinate
                                "x": span["bbox"][0],  # x-coordinate
                            }
                        )

        if not text_elements:
            return rows

        # Sort by y-coordinate to group by rows
        text_elements.sort(key=lambda x: (x["y"], x["x"]))

        # Group text elements by row (similar y-coordinates)
        current_row = []
        current_y = text_elements[0]["y"]
        y_tolerance = 5  # pixels tolerance for same row

        for element in text_elements:
            if abs(element["y"] - current_y) <= y_tolerance:
                current_row.append(element["text"])
            else:
                # New row
                if current_row:
                    rows.append(" ".join(current_row).strip())
                current_row = [element["text"]]
                current_y = element["y"]

        # Add the last row
        if current_row:
            rows.append(" ".join(current_row).strip())

        return rows

    def _export_to_json(self, output_path: Path) -> None:
        """Export extracted text to JSON file."""
        try:
            # Prepare data for JSON export
            export_data = {
                "metadata": {
                    "total_pages": self._stats.total_pages,
                    "pages_with_content": self._stats.pages_with_content,
                    "total_rows": self._stats.total_rows,
                    "extraction_config": self.config.to_dict(),
                },
                "pages": [page.to_dict() for page in self._extracted_pages],
            }

            # Write to JSON file with proper error handling
            try:
                with open(output_path, "w", encoding="utf-8") as f:
                    json.dump(export_data, f, indent=2, ensure_ascii=False)
                self.logger.info(f"Text exported to: {output_path}")
            except (IOError, OSError) as e:
                raise PDFTextExtractorError(
                    f"Cannot write to output file {output_path}: {e}"
                ) from e
            except Exception as e:
                raise PDFTextExtractorError(f"JSON serialization error: {e}") from e

        except Exception as e:
            if not isinstance(e, PDFTextExtractorError):
                raise PDFTextExtractorError(f"Failed to export to JSON: {e}") from e
            raise

    def _log_completion_stats(self) -> None:
        """Log completion statistics."""
        self.logger.info(
            f"Text extraction completed in {self._stats.processing_time:.2f}s: "
            f"{self._stats.pages_with_content}/{self._stats.total_pages} pages with content, "
            f"{self._stats.total_rows} total rows extracted"
        )

    def get_extracted_pages(self) -> List[PageText]:
        """Get the extracted page data."""
        return self._extracted_pages.copy()

    def get_stats(self) -> ExtractionStats:
        """Get current extraction statistics."""
        return self._stats


# Example usage
def main():
    """Example usage of the PDFTextExtractor."""
    # Configure extraction settings
    config = TextExtractionConfig(
        preserve_layout=True,
        include_page_numbers=True,
        include_row_numbers=True,
        min_text_length=1,
        remove_empty_pages=False,
    )

    # Create extractor
    extractor = PDFTextExtractor(config=config)

    try:
        # Extract text
        stats = extractor.extract_text(
            pdf_path="example.pdf", output_path="extracted_text.json"
        )

        print(f"Text extraction completed successfully!")
        print(f"Pages with content: {stats.pages_with_content}/{stats.total_pages}")
        print(f"Total rows extracted: {stats.total_rows}")
        print(f"Processing time: {stats.processing_time:.2f}s")
        print(f"Output file: {stats.output_file}")

        # Display sample of extracted data
        pages = extractor.get_extracted_pages()
        if pages:
            print(f"\nSample from page {pages[0].page_number}:")
            for i, row in enumerate(pages[0].rows[:3], 1):
                print(f"  Row {i}: {row}")

    except PDFTextExtractorError as e:
        print(f"Extraction failed: {e}")


if __name__ == "__main__":
    main()
