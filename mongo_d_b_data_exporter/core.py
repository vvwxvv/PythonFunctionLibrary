#!/usr/bin/env python3
"""
mongo_exporter.py — core MongoDB export logic.

The connection string (secret, same for every database) comes from
.env (MONGO_URI). database_name and output_folder are always passed
in as function arguments, typed/selected per run — never read from env,
since each database is different.

Each export run creates one timestamped folder inside output_folder:

    <database_name>_mongodb_data_YYYY_MM_DD_HH_MM_SS/
        csv/
            <collection>.csv
        json/
            <collection>.json
"""

import os
import csv
import json
import re
from datetime import datetime, date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from bson import ObjectId
from bson.json_util import dumps as bson_dumps
from dotenv import load_dotenv

load_dotenv()

_SYSTEM_DATABASES = frozenset({"admin", "local", "config"})

ProgressCallback = Optional[Callable[[int], None]]


# --------------------------------------------------------------------------
# Connection helpers
# --------------------------------------------------------------------------

def _mask_uri(uri: Optional[str]) -> str:
    """Hide the password when printing the URI to logs."""
    if not uri:
        return "(empty)"
    return re.sub(r"://([^:]+):([^@]+)@", r"://\1:****@", uri)


def _get_mongo_uri() -> str:
    """Read MONGO_URI from the environment at call time."""
    uri = os.getenv("MONGO_URI")
    if not uri:
        raise RuntimeError(
            "Missing required env var: MONGO_URI. Check your .env file."
        )
    return uri


def _get_client() -> MongoClient:
    """Create and verify a MongoClient. Caller is responsible for closing it."""
    uri = _get_mongo_uri()
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        client.admin.command("ping")
        return client
    except PyMongoError as e:
        raise RuntimeError(f"Could not connect to MongoDB: {e}") from e


# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------

def _safe_name(name: str) -> str:
    """Make a string filesystem-safe for use in a folder/file name."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name.strip())


def _json_safe(value: Any) -> Any:
    """Convert a value to something json.dump() can serialize."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _flatten_doc(doc: Dict[str, Any], parent_key: str = "", sep: str = ".") -> Dict[str, Any]:
    """
    Flatten a document for CSV output. Nested dicts get dot-joined keys;
    lists and any remaining nested structures are serialized as JSON
    strings so no data is silently dropped.
    """
    flat: Dict[str, Any] = {}
    for key, value in doc.items():
        new_key = f"{parent_key}{sep}{key}" if parent_key else key
        if isinstance(value, ObjectId):
            flat[new_key] = str(value)
        elif isinstance(value, (datetime, date)):
            flat[new_key] = value.isoformat()
        elif isinstance(value, dict):
            flat.update(_flatten_doc(value, new_key, sep))
        elif isinstance(value, list):
            flat[new_key] = json.dumps(_json_safe(value), ensure_ascii=False)
        else:
            flat[new_key] = value
    return flat


def _validate_db_collection(database_name: str, collection_name: str) -> None:
    """Validate database and collection names are non-empty strings."""
    if not database_name or not isinstance(database_name, str):
        raise ValueError("database_name is required and must be a non-empty string.")
    if not collection_name or not isinstance(collection_name, str):
        raise ValueError("collection_name is required and must be a non-empty string.")


# --------------------------------------------------------------------------
# Discovery (databases / collections)
# --------------------------------------------------------------------------

def _list_all_databases() -> List[str]:
    """List every database this connection can see (includes system DBs)."""
    with _get_client() as client:
        try:
            return sorted(client.list_database_names())
        except PyMongoError as e:
            raise RuntimeError(f"Failed to list databases: {e}") from e


def _list_exportable_databases() -> List[str]:
    """
    Same as _list_all_databases(), minus MongoDB's internal system
    databases (admin, local, config). Use this to populate a dropdown
    so users pick an exact, valid database name.
    """
    all_dbs = _list_all_databases()
    return sorted(name for name in all_dbs if name not in _SYSTEM_DATABASES)


def _list_collections(database_name: str) -> List[str]:
    """Return all collection names in the given database."""
    if not database_name or not isinstance(database_name, str):
        raise ValueError("database_name is required and must be a string.")

    with _get_client() as client:
        try:
            db = client[database_name]
            return sorted(db.list_collection_names())
        except PyMongoError as e:
            raise RuntimeError(f"Failed to list collections: {e}") from e


# --------------------------------------------------------------------------
# Export — single collection
# --------------------------------------------------------------------------

def _make_run_folder(database_name: str, output_folder: str) -> Path:
    """
    Create <database_name>_mongodb_data_YYYY_MM_DD_HH_MM_SS/ with csv/
    and json/ subfolders inside output_folder. Returns the run folder path.
    """
    timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
    folder_name = f"{_safe_name(database_name)}_mongodb_data_{timestamp}"
    run_folder = Path(output_folder) / folder_name

    (run_folder / "csv").mkdir(parents=True, exist_ok=True)
    (run_folder / "json").mkdir(parents=True, exist_ok=True)

    return run_folder


def _fetch_documents(client: MongoClient, database_name: str, collection_name: str) -> List[Dict[str, Any]]:
    """Fetch all documents from a collection using an existing client."""
    try:
        return list(client[database_name][collection_name].find())
    except PyMongoError as e:
        raise RuntimeError(f"Failed to read collection '{collection_name}': {e}") from e


def _export_collection_to_json(
    client: MongoClient, database_name: str, collection_name: str, json_folder: str
) -> str:
    """Export one collection's documents to <collection>.json. Returns the path."""
    _validate_db_collection(database_name, collection_name)
    docs = _fetch_documents(client, database_name, collection_name)

    json_path = os.path.join(json_folder, f"{collection_name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        f.write(bson_dumps(docs, indent=2, ensure_ascii=False))

    return json_path


def _export_collection_to_csv(
    client: MongoClient, database_name: str, collection_name: str, csv_folder: str
) -> str:
    """Export one collection's documents to <collection>.csv (flattened). Returns the path."""
    _validate_db_collection(database_name, collection_name)
    docs = _fetch_documents(client, database_name, collection_name)

    csv_path = os.path.join(csv_folder, f"{collection_name}.csv")

    if not docs:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            f.write("")
        return csv_path

    flattened = [_flatten_doc(doc) for doc in docs]

    # union of all keys across documents, in first-seen order, keeps CSV
    # consistent even when collections have inconsistent schemas
    fieldnames: List[str] = []
    seen = set()
    for row in flattened:
        for key in row.keys():
            if key not in seen:
                seen.add(key)
                fieldnames.append(key)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in flattened:
            writer.writerow(row)

    return csv_path


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------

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
    if not database_name or not isinstance(database_name, str):
        raise ValueError("database_name is required and must be a non-empty string.")
    if not output_folder or not isinstance(output_folder, str):
        raise ValueError("output_folder is required and must be a non-empty string.")
    if not Path(output_folder).is_dir():
        raise ValueError(f"Output folder does not exist: {output_folder}")

    if progress_callback:
        progress_callback(0)

    with _get_client() as client:
        collections = _list_collections(database_name)

        if not collections:
            if progress_callback:
                progress_callback(100)
            return {
                "database": database_name,
                "run_folder": None,
                "csv_folder": None,
                "json_folder": None,
                "collections": {},
            }

        run_folder = _make_run_folder(database_name, output_folder)
        csv_folder = run_folder / "csv"
        json_folder = run_folder / "json"

        summary: Dict[str, Any] = {
            "database": database_name,
            "run_folder": str(run_folder),
            "csv_folder": str(csv_folder),
            "json_folder": str(json_folder),
            "collections": {},
        }

        total = len(collections)
        for index, name in enumerate(collections, 1):
            try:
                doc_count = client[database_name][name].count_documents({})
            except PyMongoError as e:
                raise RuntimeError(f"Failed to count documents in '{name}': {e}") from e

            json_path = _export_collection_to_json(
                client, database_name, name, str(json_folder)
            )
            csv_path = _export_collection_to_csv(
                client, database_name, name, str(csv_folder)
            )

            summary["collections"][name] = {
                "json": json_path,
                "csv": csv_path,
                "doc_count": doc_count,
            }

            if progress_callback:
                progress_callback(int(index * 100 / total))

    return summary
