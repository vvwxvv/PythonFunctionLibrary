# Mongo DB Data Exporter

Exports data from a MongoDB database to a file for backup or analysis.

## How it works

1. Enter the MongoDB connection string and database name.
2. Select the collection you want to export.
3. Choose the export format and save location.
4. Click the "Export" button to start exporting.
5. Wait for the completion message and confirm the file is created.

## Tips

- Make sure the connection string is reachable before exporting, or it will fail.
- Large datasets take longer to export, so please wait patiently.
- Exported files may contain sensitive data, so store them securely.

## Source

- App: MongoDBDataExporterApp
- Module: MongoDBDataExporterApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    database_name: str,
    output_folder: str,
    progress_callback: ProgressCallback = None,
) -> Dict[str, Any]:
    """Export every collection in a MongoDB database to JSON and CSV.

    Creates a new timestamped run folder under ``output_folder`` containing
    ``csv/<collection>.csv`` and ``json/<collection>.json`` for each
    collection in ``database_name``. The MongoDB connection string is read
    from the ``MONGO_URI`` environment variable (via ``.env``).

    Args:
        database_name: Name of the MongoDB database to export.
        output_folder: Existing directory where the run folder is created.
        progress_callback: Optional callable receiving an integer 0..100
            progress percentage as the export advances.

    Returns:
        A summary dict with keys ``database``, ``run_folder``, ``csv_folder``,
        ``json_folder``, and ``collections`` (mapping each collection name to
        ``{"json": path, "csv": path, "doc_count": n}``). If the database has
        no collections, the folder fields are ``None`` and ``collections`` is
        empty.

    Raises:
        ValueError: If ``database_name`` or ``output_folder`` is missing or
            invalid, or if ``output_folder`` does not exist.
        RuntimeError: If ``MONGO_URI`` is not configured, the connection
            fails, or a MongoDB operation errors.
    """
    if not database_name or not isinstance(database_name, str)