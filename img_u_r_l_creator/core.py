import pandas as pd
import os
import logging
from typing import List, Optional, Tuple
from pathlib import Path
import re


class CsvCleanerError(Exception):
    """Custom exception for CsvCleaner."""

    pass


class CsvCleaner:
    """
    CSV cleaning utility that removes duplicates, cleans order numbers,
    and performs other data cleaning tasks.
    """

    def __init__(self, log_level: int = logging.INFO):
        """
        Initialize the CsvCleaner.

        Args:
            log_level: Logging level
        """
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

    def _validate_csv_path(self, csv_path: str) -> Path:
        """
        Validate CSV file path.

        Args:
            csv_path: Path to the CSV file

        Returns:
            Path object

        Raises:
            CsvCleanerError: If file doesn't exist or isn't accessible
        """
        path = Path(csv_path)

        if not path.exists():
            raise CsvCleanerError(f"CSV file does not exist: {csv_path}")

        if not path.is_file():
            raise CsvCleanerError(f"Path is not a file: {csv_path}")

        if not os.access(path, os.R_OK):
            raise CsvCleanerError(f"No read permission for file: {csv_path}")

        return path

    def _validate_output_path(self, output_path: str) -> Path:
        """
        Validate output CSV path.

        Args:
            output_path: Path for output CSV file

        Returns:
            Path object

        Raises:
            CsvCleanerError: If output path is invalid
        """
        path = Path(output_path)

        # Check if parent directory exists and is writable
        parent_dir = path.parent
        if not parent_dir.exists():
            raise CsvCleanerError(f"Output directory does not exist: {parent_dir}")

        if not os.access(parent_dir, os.W_OK):
            raise CsvCleanerError(f"No write permission for directory: {parent_dir}")

        return path

    def _clean_order_number(self, order: str) -> str:
        """
        Clean order number by removing leading zeros.

        Args:
            order: Order number string

        Returns:
            Cleaned order number
        """
        if not order or order.strip() == "":
            return ""

        # Remove leading zeros but keep at least one digit
        cleaned = order.lstrip("0")
        return cleaned if cleaned else "0"

    def _check_all_orders_same(self, orders: List[str]) -> bool:
        """
        Check if all order numbers are the same.

        Args:
            orders: List of order numbers

        Returns:
            True if all orders are the same, False otherwise
        """
        if not orders:
            return True

        # Clean all orders first
        cleaned_orders = [self._clean_order_number(order) for order in orders]

        # Check if all are the same
        return len(set(cleaned_orders)) == 1

    def clean_csv(
        self,
        input_csv: str,
        output_csv: Optional[str] = None,
        remove_duplicates: bool = True,
        clean_orders: bool = True,
        empty_same_orders: bool = True,
    ) -> Tuple[int, int, str]:
        """
        Clean CSV file by removing duplicates and cleaning data.

        Args:
            input_csv: Path to input CSV file
            output_csv: Path for output CSV file (optional, will overwrite input if None)
            remove_duplicates: Whether to remove duplicate rows
            clean_orders: Whether to clean order numbers (remove leading zeros)
            empty_same_orders: Whether to empty order field if all orders are the same

        Returns:
            Tuple of (original_count, cleaned_count, output_path)

        Raises:
            CsvCleanerError: If operation fails
        """
        try:
            # Validate input file
            input_path = self._validate_csv_path(input_csv)

            # Read CSV file
            self.logger.info(f"Reading CSV file: {input_csv}")
            df = pd.read_csv(input_csv)
            original_count = len(df)

            self.logger.info(f"Original row count: {original_count}")

            # Remove duplicates if requested
            if remove_duplicates:
                before_duplicates = len(df)
                df = df.drop_duplicates()
                after_duplicates = len(df)
                duplicates_removed = before_duplicates - after_duplicates
                self.logger.info(f"Removed {duplicates_removed} duplicate rows")

            # Clean order numbers if requested
            if clean_orders and "order" in df.columns:
                self.logger.info("Cleaning order numbers (removing leading zeros)")
                df["order"] = df["order"].astype(str).apply(self._clean_order_number)

            # Empty order field if all orders are the same
            if empty_same_orders and "order" in df.columns:
                orders = df["order"].astype(str).tolist()
                if self._check_all_orders_same(orders):
                    self.logger.info(
                        "All order numbers are the same, emptying order field"
                    )
                    df["order"] = ""

            # Determine output path
            if output_csv is None:
                output_path = input_path
            else:
                output_path = self._validate_output_path(output_csv)

            # Save cleaned CSV
            df.to_csv(output_path, index=False)
            cleaned_count = len(df)

            self.logger.info(f"Cleaned CSV saved to: {output_path}")
            self.logger.info(f"Final row count: {cleaned_count}")
            self.logger.info(f"Total rows removed: {original_count - cleaned_count}")

            return original_count, cleaned_count, str(output_path)

        except CsvCleanerError:
            raise
        except Exception as e:
            raise CsvCleanerError(f"Unexpected error during CSV cleaning: {e}")

    def get_csv_stats(self, csv_path: str) -> dict:
        """
        Get statistics about the CSV file.

        Args:
            csv_path: Path to the CSV file

        Returns:
            Dictionary with CSV statistics

        Raises:
            CsvCleanerError: If operation fails
        """
        try:
            input_path = self._validate_csv_path(csv_path)
            df = pd.read_csv(csv_path)

            stats = {
                "total_rows": len(df),
                "total_columns": len(df.columns),
                "columns": list(df.columns),
                "duplicate_rows": len(df) - len(df.drop_duplicates()),
                "file_size_mb": input_path.stat().st_size / (1024 * 1024),
            }

            # Add order statistics if order column exists
            if "order" in df.columns:
                orders = df["order"].astype(str).tolist()
                unique_orders = set(orders)
                stats["unique_orders"] = len(unique_orders)
                stats["all_orders_same"] = len(unique_orders) == 1
                stats["order_values"] = list(unique_orders)

            return stats

        except CsvCleanerError:
            raise
        except Exception as e:
            raise CsvCleanerError(f"Unexpected error getting CSV stats: {e}")


def clean_csv_file(
    input_csv: str,
    output_csv: Optional[str] = None,
    remove_duplicates: bool = True,
    clean_orders: bool = True,
    empty_same_orders: bool = True,
) -> Tuple[int, int, str]:
    """
    Convenience function to clean CSV file.

    Args:
        input_csv: Path to input CSV file
        output_csv: Path for output CSV file (optional)
        remove_duplicates: Whether to remove duplicate rows
        clean_orders: Whether to clean order numbers
        empty_same_orders: Whether to empty order field if all orders are the same

    Returns:
        Tuple of (original_count, cleaned_count, output_path)

    Raises:
        CsvCleanerError: If operation fails
    """
    cleaner = CsvCleaner()
    return cleaner.clean_csv(
        input_csv, output_csv, remove_duplicates, clean_orders, empty_same_orders
    )


def get_csv_statistics(csv_path: str) -> dict:
    """
    Convenience function to get CSV statistics.

    Args:
        csv_path: Path to the CSV file

    Returns:
        Dictionary with CSV statistics

    Raises:
        CsvCleanerError: If operation fails
    """
    cleaner = CsvCleaner()
    return cleaner.get_csv_stats(csv_path)


# Example usage and CLI interface
def main():
    """Example usage of the CsvCleaner class."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Clean CSV file by removing duplicates and cleaning data"
    )
    parser.add_argument("input_csv", help="Path to input CSV file")
    parser.add_argument(
        "--output-csv",
        help="Output CSV file path (optional, will overwrite input if not specified)",
    )
    parser.add_argument(
        "--no-remove-duplicates",
        action="store_true",
        help="Don't remove duplicate rows",
    )
    parser.add_argument(
        "--no-clean-orders", action="store_true", help="Don't clean order numbers"
    )
    parser.add_argument(
        "--no-empty-same-orders",
        action="store_true",
        help="Don't empty order field if all orders are the same",
    )
    parser.add_argument(
        "--stats-only", action="store_true", help="Only show statistics, don't clean"
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )

    args = parser.parse_args()

    # Setup logging level
    log_level = getattr(logging, args.log_level.upper())

    try:
        cleaner = CsvCleaner(log_level=log_level)

        if args.stats_only:
            # Only show statistics
            stats = cleaner.get_csv_stats(args.input_csv)
            print(f"CSV Statistics for: {args.input_csv}")
            print(f"Total rows: {stats['total_rows']}")
            print(f"Total columns: {stats['total_columns']}")
            print(f"Columns: {', '.join(stats['columns'])}")
            print(f"Duplicate rows: {stats['duplicate_rows']}")
            print(f"File size: {stats['file_size_mb']:.2f} MB")

            if "order" in stats["columns"]:
                print(f"Unique orders: {stats['unique_orders']}")
                print(f"All orders same: {stats['all_orders_same']}")
                print(f"Order values: {stats['order_values']}")
        else:
            # Clean the CSV
            original_count, cleaned_count, output_path = cleaner.clean_csv(
                args.input_csv,
                args.output_csv,
                remove_duplicates=not args.no_remove_duplicates,
                clean_orders=not args.no_clean_orders,
                empty_same_orders=not args.no_empty_same_orders,
            )

            print(f"CSV cleaning completed!")
            print(f"Original rows: {original_count}")
            print(f"Cleaned rows: {cleaned_count}")
            print(f"Rows removed: {original_count - cleaned_count}")
            print(f"Output file: {output_path}")

    except CsvCleanerError as e:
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
